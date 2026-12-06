"""Option chain model, source-agnostic.

Every vendor normalises into :class:`OptionQuote` so downstream code never knows
which feed it came from. Two rules from the research are enforced here rather
than left to callers:

* **Never mix sources inside one snapshot** (EC-31). Cboe and Nasdaq disagreed on
  summed volume by 3x on the same day, so a snapshot carries exactly one source.
* **Expired contracts stay in vendor files until the next-day roll** (EC-28), so
  parsing filters by expiry against the session date, not the wall clock.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET

if TYPE_CHECKING:
    # Annotation only: `tbot.compute.confidence` imports this module, so the
    # runtime read of the band is deferred (see `_UnstampedAge`).
    from tbot.compute.confidence import TradeableBand

log = logging.getLogger(__name__)

__all__ = ["UNSTAMPED_BAND", "UNSTAMPED_WHOLE_BOOK", "ChainSnapshot",
           "OptionQuote", "occ_symbol", "parse_cboe", "parse_occ_symbol"]

UNSTAMPED_BAND = "band"
"""``ChainSnapshot.quote_age_for(unstamped_scope=...)``: an unstamped row is aged
over its own tradeable band. The default, and the ENTRY-side reading."""

UNSTAMPED_WHOLE_BOOK = "whole_book"
"""``ChainSnapshot.quote_age_for(unstamped_scope=...)``: an unstamped row is aged
at the whole book's oldest stamp (DATA-AGE F1). The reading every call that feeds
a SELL decision passes, as a string literal so a call site reads as intent."""

# OCC 21-character symbol: root(6, space-padded) + YYMMDD + C/P + strike(8, x1000)
#
# The canonical form pads the root with spaces to six characters -- "TSLA  260904
# C00050000" -- and this pattern cannot match a space. Cboe happens to emit the
# unpadded form, so the padding was never exercised; had the vendor switched to
# canonical OCC, every one of the 4,720 rows would have raised ValueError into a
# bare `except ValueError: continue`, and the bot would have seen an empty chain
# with no exception, no counter and no log line. `_squeeze` removes the padding
# before matching, which is why the spaces are stripped rather than matched: they
# are layout, never part of a root.
_OCC_RE = re.compile(r"^(?P<root>[A-Z0-9]{1,6})(?P<yy>\d{2})(?P<mm>\d{2})(?P<dd>\d{2})(?P<right>[CP])(?P<strike>\d{8})$")


def _squeeze(symbol: str) -> str:
    """Drop the space padding an OCC symbol may carry.

    Spaces appear in an OCC symbol only as right-padding of the root to six
    characters. Removing them all is therefore lossless, and it makes the parser
    accept both the canonical 21-character form and the unpadded form vendors
    actually send.
    """
    return symbol.replace(" ", "")


def parse_occ_symbol(symbol: str) -> tuple[str, dt.date, str, float]:
    """Return ``(root, expiry, right, strike)`` from an OCC symbol.

    The root matters: after a corporate action the OCC issues a non-standard root
    such as ``TSLA1`` whose deliverable is not 100 shares (EC-20). Callers refuse
    those; this function only reports what it sees.
    """
    m = _OCC_RE.match(_squeeze(symbol))
    if not m:
        raise ValueError(f"not an OCC symbol: {symbol!r}")
    g = m.groupdict()
    expiry = dt.date(2000 + int(g["yy"]), int(g["mm"]), int(g["dd"]))
    return g["root"], expiry, g["right"], int(g["strike"]) / 1000.0


def occ_symbol(root: str, expiry: dt.date, right: str, strike: float) -> str:
    """Build an OCC symbol in this system's **one canonical spelling**.

    Unpadded -- ``"TSLA260918C00370000"``, nineteen characters for a four-letter
    root -- and never the twenty-one character, space-padded
    ``"TSLA  260918C00370000"`` the OCC itself writes on a clearing record.

    **There were two spellings and they had never met.** Every producer above
    the broker layer emits the unpadded form: ``parse_cboe`` stores the vendor's
    own ``option`` field with any padding squeezed out, ``nasdaq_chain._occ``
    builds one, and ``yahoo_chain`` passes ``contractSymbol`` through. The
    padded form existed in exactly two places, both inside
    ``broker/webull.py``, and neither was ever compared against a chain symbol
    except through ``.replace(" ", "")`` -- which is why nothing had failed yet.

    It would have failed the moment ``reconcile`` started booking fills.
    ``Portfolio.positions`` is keyed on the raw ``Fill.occ_symbol`` and
    ``option_contract.occ_symbol`` is the ledger's key for a contract, so the two
    spellings are two different contracts everywhere above the adapter: a
    discovered sell of a position the book holds would have been refused as "a
    sell with no position open" (``portfolio.py:169``), and the ledger would have
    grown a second contract row whose root parsed as ``"TSLA  "`` --
    ``storage/trades._parse_occ`` takes the root as everything left of the last
    fifteen characters, spaces included.

    Unpadded wins because it is what is already on disk. The live ledger on
    2026-09-14 holds one contract, ``TSLA260916C00385000``, written by the two
    fills of that session's single round trip.

    **Proved, not asserted.** The symbol is parsed back with
    :func:`parse_occ_symbol` before it is returned, and anything that does not
    survive the round trip raises rather than being handed to a venue. A symbol
    that cannot be reproduced is not one to name a contract with.
    """
    r = (root or "").strip().upper()
    if not (1 <= len(r) <= 6) or not r.isalnum():
        raise ValueError(f"not an OCC root: {root!r}")
    w = (right or "").strip().upper()
    if w not in ("C", "P"):
        raise ValueError(f"not an option right: {right!r}")
    if not 2000 <= expiry.year <= 2099:
        # ``%y`` keeps two digits, so 1999 and 2099 write the same six
        # characters. Outside this window the format is lossy and the symbol
        # would name a contract a century away from the one meant.
        raise ValueError(f"an OCC symbol cannot express the year {expiry.year}")
    if not math.isfinite(strike) or strike <= 0:
        raise ValueError(f"not a strike: {strike!r}")
    thousandths = round(float(strike) * 1000)
    if not 0 < thousandths <= 99_999_999:
        raise ValueError(f"strike {strike!r} does not fit the OCC strike field")
    built = f"{r}{expiry:%y%m%d}{w}{thousandths:08d}"
    back = parse_occ_symbol(built)
    if back[:3] != (r, expiry, w) or abs(back[3] - float(strike)) > 5e-4:
        raise ValueError(
            f"{r} {expiry} {w} {strike} builds {built!r}, which reads back as "
            f"{back}; refusing to name a contract this code cannot reproduce")
    return built


@dataclass(frozen=True, slots=True)
class OptionQuote:
    """One contract at one instant, from one source."""

    occ_symbol: str
    root: str
    expiry: dt.date
    right: str            # "C" | "P"
    strike: float
    bid: float
    ask: float
    bid_size: float | None      # None means the source does not publish sizes
    ask_size: float | None
    last: float
    volume: float
    open_interest: float
    iv: float
    delta: float
    gamma: float
    theta: float
    vega: float

    volume_known: bool = True
    """Whether the source published a volume, or ``volume`` is a stand-in.

    Measured on the live Nasdaq chain of 2026-09-09: of the 2,201 rows with a
    usable two-sided quote, **36.8% carry ``--`` for volume and 28.9% for open
    interest**. Reading ``--`` as zero is the "unknown is never zero" mistake.
    Every consumer happens to read the zero conservatively -- R3 rejects, the
    flow factor goes neutral, GEX excludes the row -- so no money was at risk;
    what was wrong is that nothing recorded that the number was a substitution.

    A flag rather than ``float | None``, following the ``sizes_known``
    precedent: making the number Optional would push ``None`` through every
    arithmetic consumer of volume and open interest to express a distinction
    only a few of them can act on. Cboe publishes a figure on all 4,720 rows of
    the captured chain -- 3,592 of them a zero that means zero -- so the default
    is True and a source that publishes nothing sets it False.
    """
    open_interest_known: bool = True

    iv_known: bool = True
    """Whether ``iv`` is a volatility anybody solved.

    The same shape and the same reason as ``vega_known`` below, applied to the
    number the other four greeks are derived *from*. ``nasdaq_chain`` used to
    write ``implied_vol(...) or 0.0``, which turned the solver's ``None`` into a
    confident zero -- and then wrote ``vega_known=True`` beside it, because a
    float zero is not falsy enough for anyone to notice.

    It is currently True on exactly the rows ``vega_known`` is True on, because
    every parser in this tree that fails to solve a volatility also fails to
    derive a vega from it. That is a fact about today's parsers, not a reason to
    read one flag off the other: Cboe publishes an implied volatility on rows
    whose vega it omits, and "safety by coincidence of two assignments is not
    safety" is a lesson this file already records elsewhere. Each flag states
    its own column's provenance.
    """

    vega_known: bool = True
    """Whether ``vega`` is a number anybody computed.

    ``nasdaq_chain._build`` and ``yahoo_chain.build_quote`` both write
    ``vega=0.0`` with a comment saying it is "not needed downstream" -- which
    was true while nothing read it, and stopped being true the moment the
    per-contract book started being recorded for research. A zero that means
    "nobody worked this out" is indistinguishable, on disk and a year later,
    from a zero the vendor published, and the whole point of that record is
    that a modelled number must never read as a recorded one.

    The same shape as ``volume_known`` and ``open_interest_known``, and for the
    same reason: a flag rather than ``float | None``, so no arithmetic consumer
    of vega has to learn about ``None`` to express a distinction only the
    recorder acts on. Cboe publishes a vega on every row, so the default is
    True and a parser that computes none sets it False.
    """

    last_trade_at: dt.datetime | None = None
    """When this contract last traded, per the source. ``None`` when unstated.

    Timezone-aware or absent; a naive stamp is never stored. Cboe publishes one
    on 4,216 of the captured book's 4,720 rows, in US Eastern with no suffix
    (EC-33), and they run *weeks* old -- which is exactly why it is worth
    keeping: a ``last`` price with no idea how old it is tells a study nothing,
    and the same price stamped three weeks ago tells it that the contract does
    not trade.

    It is still not used to price anything. ``snapshot_ts`` dates the quotes and
    this dates one trade, and conflating the two is the mistake ``parse_cboe``
    already refuses to make; the change is that the stamp is now written down
    rather than dropped.

    **On Webull, read it as the vendor price stamp, not as the time of a trade**
    (DATA-8, 21 Nov 2026). ``last_trade_time`` moves like a quote stamp there: 915
    of 3,096 pre-market rows carried a "last trade" after 07:00, when no option
    trades, and in the one row captured live it was byte-identical to
    ``quote_time``. So it dates the vendor's price, whatever the price is. The
    field and the option-book column keep the name ``last_trade_at``: 13 test files
    and the parquet history carry it, and a rename would orphan them. ``None`` is
    unknown, as ever.
    """

    quoted_at: dt.datetime | None = None
    """When a venue says the fields named in :attr:`field_sources` were true.

    ``None`` -- the normal case, and every row this bot has ever recorded --
    means nobody stamped this contract and its age is whatever the snapshot
    assumes. A value here is the one thing no free chain in this tree
    publishes: a **measured** staleness for one contract, rather than the
    hard-coded 900 seconds `ChainSnapshot.assumed_delay_s` stands in with.

    A *primary* source that stamps its own rows -- ``webull_chain`` is the one
    in this tree -- writes this too, on every row the vendor answered WITH a
    ``quote_time`` (hot or warm; a row answered without one keeps ``None``,
    never a stamp borrowed from the cycle's clock), for the same
    reason and by the same field: there is no second producer here, "a second
    source stamped this contract" and "the book's own source stamped this
    contract" are the same fact from this attribute's point of view, and
    :meth:`ChainSnapshot.quote_age_for` reads either the same way. What
    differs is :attr:`field_sources`, which stays empty on a primary book's
    own rows -- the source of the *quote itself* is on
    :attr:`ChainSnapshot.source`, and :attr:`field_sources` names only a
    field borrowed from somewhere else, which a primary book never does.

    What it may move, and what it may not. It never refreshes ``bid`` and
    ``ask``: those came from the snapshot's own source and are exactly as old
    as that source says, and no second venue's clock can make them younger.
    :func:`tbot.compute.confidence.assess_data` reads it in **one direction
    only** -- it may raise the age the data score is computed at, never lower
    it -- and :meth:`ChainSnapshot.quote_age_for` applies the same rule to the
    one number ``r9_quote_freshness`` gates on. Reading it in the other
    direction would be the Cboe header-stamp mistake in a new costume: "the
    header stamp is honest about when the *file* was written. It says nothing
    about when the *prices* were true."

    Attached to every row a second source answered about, whether or not that
    row had a gap to fill. A row's completeness is a fact about the chosen
    source; how old the second source says its numbers are is a fact about
    time, and letting the first gate the second discarded the worse
    measurement on precisely the rows that had nothing else wrong with them.

    Timezone-aware or absent. A naive stamp is an error rather than a
    default-to-UTC, and :class:`tbot.data.quote_overlay.Overlay` refuses one at
    construction so it can never reach a quote.
    """

    field_sources: tuple[tuple[str, str], ...] = ()
    """Per-field provenance: ``(field name, source name)``, sorted, for every
    value that did **not** come from this snapshot's own source.

    Empty on every row every parser in this tree produces, which is what makes
    a non-empty one meaningful. "Never mix sources inside one snapshot" is the
    standing rule and this is the narrow, named exception it was written for: a
    gap the chosen source published nothing for, filled from a second source,
    with the second source's name travelling on the field itself rather than on
    the snapshot. A snapshot-level ``greeks_source`` cannot express "these five
    rows' greeks are Webull's and the other 2,288 are solved here", and a study
    that cannot tell them apart will average them.

    A tuple of pairs rather than a dict because :class:`OptionQuote` is frozen
    and hashable-by-construction, and because the storage layer writes it as
    one stable string. Read it with :meth:`source_of`.
    """

    fetched_at: dt.datetime | None = None
    """The START INSTANT of the read this row's answer was fetched in, as this builder's clock has it, or
    ``None`` when the producer does not say (N22 a, 20 Nov 2026; record only).

    **Exactly: the cycle's ``now``, not the instant the answer arrived.** An answer can arrive up to the
    chain wall (16 s) after the read began; this is the same convention ``WebullChainBuilder._warm_received_at``
    already has, which is why a carried copy's ``fetched_at`` is the start of the read that fetched it.
    Not the vendor's stamp (:attr:`quoted_at`: when the venue says the quote was true) and not the book's
    ``ingest_ts`` (when the snapshot was assembled). A row answered in the read that built the snapshot has
    that read's instant; a copy held in a cache from an earlier read (:attr:`carried`) has the earlier read's,
    which is the whole point: a row fetched ten minutes ago and re-written with this read's ``ingest_ts``
    is told apart from a fresh one by this field. Timezone-aware or absent, like :attr:`quoted_at`. Only
    ``webull_chain`` sets it. ``None`` means unknown, never "just now": every other source in this tree
    leaves it ``None``, and the option book then records NULL. No decision reads it yet (the readers are
    carried to a later build). ``quote_overlay`` keeps it while it merges fields from another source
    (:attr:`field_sources` says which)."""

    carried: bool | None = None
    """True when this row is a copy of an answer fetched in an EARLIER read, held in the builder's warm cache
    and written into this snapshot again; False when it was fetched in the read that built the snapshot;
    **None when the producer does not say** (N22 a, 20 Nov 2026; record only). Every source but
    ``webull_chain`` leaves it None, and so does the option book (NULL): unknown is not False, and a reader
    of ``q.carried`` alone must not read "not carried" off a source that never said (review C9; the first
    version defaulted to False and the 19 Nov plan's interface table said ``bool = False``). On 19 Nov 43
    percent of the session's book rows were copies carrying a fresh ``ingest_ts``
    (``docs/research/frozen-quote-check-2026-11-19.md``)."""

    delta_known: bool | None = None
    gamma_known: bool | None = None
    theta_known: bool | None = None
    """Whether the vendor PUBLISHED this greek, or the float is the stand-in ``0.0`` (DATA-8, 21 Nov 2026;
    record only). The same shape as ``vega_known`` and ``iv_known``, and for the same reason: a vendor that
    sent no delta and a vendor that sent a delta of zero read the same in the float, and in the option book.

    **Tri-state, and ``None`` is the default.** ``True`` and ``False`` are set only by a producer that can
    tell, which is the Webull quote parser (``quote_from_snapshot``, from the presence of the key). Every other source
    (Cboe, Nasdaq, Yahoo, the replays) leaves them ``None`` -- it never said -- and the option book stores
    NULL for it, never True. The default is not ``True`` on purpose: Nasdaq solves its delta, gamma and
    theta from an implied volatility and writes zeros when the solve refuses, so a default of True would
    call a failed solve a measurement (``iv_known`` is the flag that says the solve failed there). A source
    that starts to say sets all three beside the value. No reader reads them yet; ``quote_overlay`` keeps
    whatever the quote it merges into carried, so an overlaid greek set (``field_sources`` names it) leaves
    them as they were.

    A published NaN or infinity is NOT a published greek: the producer sets the flag False for one (the
    float is whatever it always was)."""

    last_known: bool | None = None
    """Whether :attr:`last` is a TRADE price the vendor published, or a stand-in (DATA-8 review S5, 21 Nov
    2026; record only). **False** when the producer built ``last`` from something that is not a last trade:
    the Webull parse reads ``price or close or 0.0``, so with no usable ``price`` the float is the PREVIOUS
    CLOSE (a positive number) or the stand-in 0.0, and a close is not a last trade. ``True`` when ``last`` is
    the vendor's own finite, positive price. **None when the producer does not say** (every other source),
    and the book then judges the float alone (finite and above zero). The float itself never changes
    (``compute.contracts`` reads ``q.mid or q.last`` and ``compute.flow`` reads ``q.last``): only the option
    book reads this, and stores NULL in ``last`` when it is False."""

    # ---- derived, and deliberately not stored twice ----
    def source_of(self, field: str) -> str | None:
        """Who supplied ``field``, or ``None`` when the snapshot's source did.

        ``None`` is not "unknown": it means this value came from wherever
        :attr:`ChainSnapshot.source` says the rest of the book came from.
        """
        for name, src in self.field_sources:
            if name == field:
                return src
        return None

    @property
    def overlaid_fields(self) -> tuple[str, ...]:
        """The fields on this quote that came from somewhere else."""
        return tuple(name for name, _ in self.field_sources)

    @property
    def has_vendor_stamp(self) -> bool:
        """Whether a second source stamped its answer for this contract.

        **Not** named ``age_is_measured``, and that is deliberate. Three
        different things in this tree could reasonably carry that name and two
        of them were served to the dashboard under the same JSON key on
        different endpoints:

        =============================================  =======================
        ``ChainSnapshot.age_is_measured``              the *publisher* stamped
                                                       the whole book, so
                                                       ``data_age_s`` is a
                                                       subtraction rather than
                                                       an assumed delay
        ``OptionQuote.has_vendor_stamp`` (this)        a *second* source
                                                       stamped *this contract*
        ``DataAccuracy.staleness_is_measured``         the age
                                                       ``assess_data`` scored
                                                       at came from a
                                                       measurement rather than
                                                       the assumption
        =============================================  =======================

        They answer different questions and can disagree in every combination:
        a book with ``age_is_measured`` False can hold twenty rows with
        ``has_vendor_stamp`` True and still score at the assumed age, because a
        measurement that came back *better* than the assumption does not bind.

        On a primary book that stamps its own rows (``webull_chain``), this is
        True on every row the vendor stamped -- "a second source" and "the
        book's own source" collapse to one producer, and the property still
        answers the same question: was *this contract* stamped, whoever
        stamped it. It says nothing about the book as a whole:
        ``ChainSnapshot.age_is_measured`` is False on such a book whenever a
        declared delay worse than the measured stamps decided its age
        (``age_basis == "declared_delay"``), with every row still stamped.
        """
        return self.quoted_at is not None

    def measured_age_s(self, asof: dt.datetime) -> float | None:
        """Seconds between ``asof`` and the venue's stamp, or ``None``.

        Clamped at zero for the reason ``ChainSnapshot.data_age_s`` is: a
        vendor clock 26 seconds ahead of this machine's produced a negative age
        once already, and nothing downstream expects data that is fresher than
        now.

        The clamp is for SKEW, not for a wrong stamp: a stamp hours ahead
        would read as age zero here. The one producer of per-row stamps on a
        primary book, ``webull_chain``, never attaches a stamp more than
        ``quote.MAX_CLOCK_AHEAD_S`` ahead of its ingest clock (it ships the row
        unstamped, and :meth:`ChainSnapshot.quote_age_for` ages that at the
        oldest stamp among the rows in its own tradeable band on an entry, or
        the whole book's when it has none or on an exit). DATA-AGE F2,
        DATA-AGE-BAND.
        """
        if self.quoted_at is None:
            return None
        return max(0.0, (asof - self.quoted_at).total_seconds())

    @property
    def mid(self) -> float | None:
        """Mid price, or ``None`` when the quote is one-sided or crossed.

        A mid built from a zero or crossed quote is a phantom price (EC-39), so
        it is not produced at all rather than produced and flagged.
        """
        if not (math.isfinite(self.bid) and math.isfinite(self.ask)):
            # NaN defeats every guard written as a comparison: `nan <= 0`,
            # `nan > ask` and `nan > max_spread_fraction` are all False, so a
            # NaN quote passed the mid check, the premium floor, the spread cap
            # and the position cap, and reached an order intent. Python's json
            # module parses a bare `NaN` token by default, so this needs no
            # vendor malice -- one malformed field is enough.
            return None
        if self.bid <= 0 or self.ask <= 0 or self.bid > self.ask:
            return None
        return (self.bid + self.ask) / 2.0

    @property
    def spread(self) -> float | None:
        m = self.mid
        return None if m is None else self.ask - self.bid

    @property
    def spread_fraction(self) -> float | None:
        """Bid-ask as a fraction of mid. The single most decision-relevant number."""
        m = self.mid
        if m is None or m == 0:
            return None
        return (self.ask - self.bid) / m

    @property
    def sizes_known(self) -> bool:
        """Whether the source publishes displayed size.

        Yahoo does not. That is different from a size of zero, and conflating
        the two makes an unfillable quote look identical to an unknown one.
        """
        return self.bid_size is not None and self.ask_size is not None

    @property
    def is_standard(self) -> bool:
        """A non-standard root has a non-100 deliverable and is never traded."""
        return self.root.isalpha()

    def dte(self, asof: dt.date) -> int:
        return (self.expiry - asof).days

    def cost_per_contract(self, side: str = "ask") -> float:
        px = self.ask if side == "ask" else self.bid
        return px * 100.0

    def round_trip_friction(self, crossing: float = 1.0) -> float | None:
        """Dollar cost of crossing the spread to enter and exit one contract.

        ``crossing=1.0`` is the realistic central case: half the spread each way,
        which totals one full spread. ``crossing=2.0`` is the stress case of
        crossing fully both ways.
        """
        s = self.spread
        return None if s is None else s * 100.0 * crossing


@dataclass(frozen=True, slots=True)
class ChainSnapshot:
    """A whole chain at one instant from exactly one source."""

    source: str
    snapshot_ts: dt.datetime      # the source's own stamp, or our ingest time
    ingest_ts: dt.datetime        # when we received it
    spot: float
    quotes: list[OptionQuote] = field(default_factory=list)
    publisher_stamped: bool = True
    """Whether ``snapshot_ts`` came from the source or was assumed.

    Yahoo publishes no timestamp on its option chain. Using our ingest time as
    the snapshot time made ``data_age_s`` report zero, which claims a freshness
    nobody verified. When this is False the age is the *assumed* delay, not a
    measured one.
    """
    assumed_delay_s: float = 0.0
    """Delay applied when the publisher gives no timestamp.

    Free web option quotes are conventionally 15 minutes behind. Assuming zero
    would let the bot price a trade as though it had live data.
    """
    age_basis: str | None = None
    """Which evidence :attr:`data_age_s` actually rests on, when a producer
    states it: ``"measured_stamps"`` (the median vendor stamp alone, with no
    declared delay involved, or one not worse than the stamp -- an equal one
    included) or ``"declared_delay"`` (a vendor-declared delay strictly worse
    than the measured stamp, or standing in for one that never arrived).
    ``None`` when a
    producer has not said -- every source in this tree predating this field
    leaves it at that default, and nothing about their behaviour changes.

    **What it does and does not decide.** :attr:`publisher_stamped` and
    :attr:`assumed_delay_s` alone still decide :attr:`data_age_s` and
    :attr:`age_is_measured`, exactly as before this field existed; neither
    reads this one. It is **not** purely informational any more, though: one
    thing downstream branches on whether it is set, and that is
    :meth:`quote_age_for`. ``age_basis is not None`` is how a book says its rows
    carry their own vendor stamps, wherever the vendor sent one
    (``webull_chain`` is the one producer in this tree that sets it), and on
    such a book a row with no ``quoted_at`` is not read at the book's age -- the
    MEDIAN stamp, fresher than a row stamped hours ago -- but at the oldest
    stamp among the stamped rows in its OWN tradeable band
    (:class:`~tbot.compute.confidence.TradeableBand`; DATA-AGE-BAND) when the
    age feeds an ENTRY, and at the whole book's oldest stamp
    (:attr:`measured_age_s`) when it has no band to be judged in or when the age
    feeds a SELL (``quote_age_for(unstamped_scope="whole_book")``), still
    worse-of with :attr:`data_age_s`, so a declared delay that beat the stamps is
    never read below. With no stamped row at all (the
    declared-delay fallback) there is no oldest stamp to read and the row keeps
    :attr:`data_age_s`; a book that leaves this ``None`` is read exactly as
    before (DATA-AGE F1). Which of the two bases won (``"measured_stamps"`` or
    ``"declared_delay"``) changes nothing: only whether the field is set does.

    It exists because :attr:`publisher_stamped` alone can understate what a
    "worse of measured and declared" book actually knows
    (:mod:`tbot.data.webull_chain`, design section 10's N1): when the
    declared delay is only marginally worse than a nearly-as-old measured
    stamp, the book still carries `publisher_stamped=False` with a SMALL
    `assumed_delay_s` (just the excess), which is the same shape a book that
    was never stamped at all produces with a LARGE one -- a feed sitting
    right at its own declared delay can flip between the two from cycle to
    cycle, and `assumed_delay_s`'s own size is the only way to tell them
    apart today. This field says outright which basis actually won, so a
    reader is never left inferring "was this a declared delay or a measured
    stamp" from the magnitude of a number that was never meant to answer it.
    """
    underlying_last: float | None = None
    """The underlying's own last trade, when the source ships one.

    Separate from :attr:`spot` on purpose. ``spot`` is derived from the option
    book by put-call parity and is therefore exactly as old as the book -- 900
    seconds. This is the *stock's* price, and on Nasdaq it arrives in the same
    payload and is genuinely real-time: measured 2026-09-09, its ``AS OF``
    matched the capture minute on 11 of 11 polls and it agreed with an
    independent real-time quote to a median of $0.012, max $0.110.

    Reading one as the other is precisely the defect this field exists to end.
    Its value here is to corroborate a real-time spot from elsewhere without a
    second request or a second vendor, so a delayed book can be corrected on a
    number two sources agree about.
    """
    underlying_last_ts: dt.datetime | None = None
    """When that print happened, per the source. ``None`` when unstated."""

    solved_rates: dict[dt.date, float] = field(default_factory=dict)
    """Risk-free rate per expiry, for the rows *this system* solved itself.

    Nasdaq ships no implied volatility, so ``nasdaq_chain`` solves one from the
    quoted mid at some rate ``r`` and derives delta, gamma and theta from it.
    Whatever ``r`` was, everything downstream must price back at the same
    number: measured on the 2026-09-03 book rebuilt that way, solving at 4.00%
    and pricing at the 3.81% one-month rate moves the theoretical value by a
    median of **$1.50 per contract** and stops it reproducing the market's own
    mid at all, while solving and pricing at the same rate makes the whole 19
    basis points worth $0.0001 a contract. The mismatch is four orders of
    magnitude larger than the thing it was introduced to fix.

    Carrying the rate on the snapshot rather than re-reading the live curve at
    pricing time is what makes that structural instead of a race: the curve is
    refreshed on a background thread and does change -- once when it first
    loads, and again after the Treasury publishes -- and a snapshot solved
    before that flip and priced after it is exactly the mismatch above. Never
    mix sources inside one snapshot; the rate is one of the sources.

    Empty means the rows carry the **vendor's** implied volatility, solved by
    the vendor at a rate it does not publish. Cboe and Yahoo are both in that
    position. Unknown is not zero and it is not 4.00% either, so nothing is
    recorded and the pricing side falls back to the measured curve.
    """

    solved_rate_source: str | None = None
    """Where those rates came from: ``"treasury"``, ``"default"``, ``"caller"``.

    ``None`` when :attr:`solved_rates` is empty. Provenance travels with the
    result: a book solved on the documented constant is not the same claim as
    one solved on the published curve.
    """

    greeks_source: str | None = None
    """Whose numbers ``iv``, ``delta``, ``gamma``, ``theta`` and ``vega`` are.

    Free text rather than a two-valued flag, because the truth on this feed set
    is not two-valued and rounding it to two would be the blending this project
    forbids:

    ``"vendor"``
        Cboe. It publishes implied volatility and all four greeks and they are
        stored exactly as sent.
    ``"solved"``
        Nasdaq. It publishes neither, so ``nasdaq_chain`` solves an implied
        volatility from the quoted mid and derives delta, gamma and theta from
        it, at the rate in :attr:`solved_rates`.
    ``"vendor_iv_solved_greeks"``
        Yahoo. The implied volatility is the vendor's; the greeks are computed
        here from it. One snapshot, two tiers, and naming it is the only way a
        later study can tell which column is which.
    ``None``
        A snapshot from somewhere that has not said. Evidence of neither, and
        the conservative reading is that the greeks are unattributed.

    :attr:`solved_rates` answers a narrower question -- what rate the solve used
    -- and cannot stand in for this one: Yahoo leaves it empty while still
    modelling three of the five numbers.

    It is a label, not a safety device. Nothing in the trading path branches on
    it; :mod:`tbot.storage.option_book` writes it beside every recorded row so
    that a modelled delta can never be read back as a recorded one.
    """

    greeks_solved_at: dt.datetime | None = None
    """The instant the modelled greeks on these rows were priced at.

    ``None`` means nobody here solved anything -- Cboe publishes its own -- or
    that the row predates this field. It is **not** :attr:`snapshot_ts` and must
    never be merged with it: ``snapshot_ts`` is where :attr:`data_age_s` starts
    measuring and already has :attr:`assumed_delay_s` added to it, so writing
    the pricing instant there would subtract the 900-second delay once and add
    it back once, reporting a 900-second-old book as half an hour old.

    **That reason is correct and it only ever covered the 900 seconds.** Out of
    session the gap is not a delay to be double-counted, it is a closed market,
    and leaving it out of the age silently dropped it: 78.9% of the recorded
    Nasdaq rows are struck before their own ``data_age_s`` claims, by up to
    35.6 hours. :attr:`priced_age_s` is what reads this field, and
    :meth:`quote_age_for` takes the worse of the two so a gate cannot read the
    constant while the pricing reads the calendar.

    It exists because ``greeks_source`` can say *whose* the numbers are and
    cannot say *when* they were true, and until 2026-09-20 the answer was "at
    the instant the file arrived" on a book the same module declares a quarter
    of an hour old -- and a whole weekend old out of session, which is
    **78.9%** of the 1,542,182 Nasdaq rows recorded so far, read-only at 2026-09-21T02:26Z.
    Those rows read back
    NULL here, which is the point: a study can tell them from the corrected ones
    rather than averaging the two tiers together.

    Timezone-aware or absent. See :func:`tbot.data.nasdaq_chain.quotes_struck_at`
    for how it is derived and for what the correction was measured to be worth.
    """

    underlying_realtime: bool | None = None
    replayed: bool = False
    """This book is a re-parse of the body the source LAST returned, because its
    minimum interval had not elapsed and nothing was asked this cycle.

    The prices are real and every staleness gate binds on it exactly as on a
    fetched book -- `snapshot_ts` is the payload's own stamp, so its age grows
    on each replay. What it must NOT do is earn the source a health record: a
    host nobody asked has neither succeeded nor failed. This repository has
    already paid for the mirror image, where a breaker that was skipping Cboe
    still accrued two failures a cycle, and three failures make a critical
    source DEAD.
    """
    """Whether :attr:`underlying_last` is a live print or one as old as the book.

    Three states, and the third one is the point.

    ``True`` -- measured live, so a delayed mark may be corrected towards it.
    ``False`` -- measured *delayed*, so it must not be: a book and an underlying
    struck at the same instant differ by nothing, and shifting by nothing only
    relabels a stale recorded mark as a modelled one. ``None`` -- the source
    never said, which is evidence of neither.

    ``None`` permits rather than refuses, deliberately and narrowly. This flag
    is a **label**, not a safety device: :mod:`tbot.compute.freshmark` keeps its
    own guards -- the 0.30-0.65 delta band, the $0.75 spot-disagreement veto,
    the $0.25 minimum move, warmup and close -- and each of them refuses on
    absent or non-finite input already. The one in-tree source that leaves this
    unstated is Nasdaq, whose underlying print *was* measured real-time (median
    $0.012 against an independent feed; see :attr:`underlying_last`), so reading
    unstated as delayed would switch the correction off on the only source it
    was ever measured to help.
    """

    book_scope: str | None = None
    """How much of what the producer meant to hold this book holds: ``"full"`` or ``"partial"``;
    **``None`` when the producer does not say** (DATA-2, 21 Nov 2026; record only).

    ``webull_chain`` is the one producer that says. It selects a hot band and a warm tier every read
    and asks a slice of the warm tier; the book is ``"full"`` only when EVERY selected symbol (hot and
    warm) is held in it, answered in this read or carried from an earlier one, and ``"partial"``
    otherwise. Out of session that is the normal case (the hot band plus one 120-symbol warm slice, no
    carried copies: 441 to 512 contracts against 1,082 at the close on 19 and 20 Nov), and it is not
    rare in session either, because the warm tier is swept in slices (on 19 Nov the cache held about
    half of it). So a session book is usually ``"partial"`` too; the word describes the book, and
    :attr:`session_phase` says when it was read. Cboe, Nasdaq, Yahoo and every replay leave it
    ``None``: unknown is never ``"full"``, and a reader of this field alone must not read "the whole
    chain" off a source that never said. Stored beside ``chain_summary``, ``gex_levels`` and every
    option-book row. No decision reads it."""

    @property
    def session_phase(self) -> str | None:
        """``pre``, ``session``, ``post`` or ``closed`` at the instant this book was RECEIVED
        (:attr:`ingest_ts`), from the exchange calendar; ``None`` when that cannot be said
        (:mod:`tbot.data.session_phase`). Not the vendor's stamp: a book read at 21:15 Eastern carries
        a vendor stamp of 16:00:00, and it is the reading that describes what the book holds. Derived
        and never stored on the snapshot; the recorders write it beside the rows."""
        from tbot.data.session_phase import session_phase
        return session_phase(self.ingest_ts)

    @property
    def correction_available(self) -> bool:
        """Whether a delayed mark could be corrected against this snapshot at all.

        Not a promise that any mark *will* be corrected -- freshmark decides
        that per contract and per cycle. This answers the prior question that
        had no answer anywhere: whether the source this cycle chose can support
        the correction in principle.

        It had to be asked because the answer was silence. Cboe won 9 of 299
        regular-session cycles on 2026-09-08 (3.0%) and 8 of 77 on 2026-09-09
        (10.4%), and would win **100%** of them the moment Nasdaq is
        unavailable. On every one of those cycles the correction was off and
        nothing said so -- no log line, no field, nothing the dashboard could
        show. A feature that is silently off is the defect, not the silence
        around it.
        """
        return self.underlying_last is not None and self.underlying_realtime is not False

    @property
    def correction_unavailable_reason(self) -> str | None:
        """Why no mark can be corrected on this source, in words, or ``None``.

        Words rather than a flag because the two reasons want different
        operator responses: a source that publishes no underlying at all may
        have changed its payload, while a source whose underlying is as delayed
        as its book is behaving exactly as documented and simply cannot support
        the feature.
        """
        if self.underlying_last is None:
            return f"{self.source} publishes no underlying print in this payload"
        if self.underlying_realtime is False:
            return (f"{self.source}'s underlying print is as delayed as its own "
                    f"option book, so there is no live price to correct towards")
        return None

    @property
    def correction_spot(self) -> float | None:
        """The live price a delayed mark may be corrected *towards*, or ``None``.

        This is the number the trading loop should hand to
        :func:`tbot.compute.freshmark.shift_marks` as ``live_spot``. It exists
        because the flag above had a producer, tests and no reader: the only
        thing keeping Cboe's 900-second-old price out of ``live_spot`` was that
        on this one source ``spot`` and ``underlying_last`` happen to be
        assigned from the same expression, so the move came out at exactly
        zero. Safety by coincidence of two assignments is not safety -- one
        future edit to either line reinstates a correction against a price that
        is as old as the thing it is correcting.

        Reading this property instead makes the refusal structural: a source
        that has measured its own underlying delayed cannot contribute a
        ``live_spot`` at all, whatever the two numbers happen to be.
        """
        return self.underlying_last if self.correction_available else None

    @property
    def liveness_ts(self) -> dt.datetime | None:
        """``underlying_last_ts``, but only when it measures the *vendor's* liveness.

        The router uses the underlying's own print time as a source-health
        content clock, because a constant assumed age cannot detect a frozen
        feed -- "a 200 response is not health". That reasoning holds only for a
        print that is struck now. A print that shares the option book's cutoff
        stops moving when the book does, and Cboe stamps no extended-hours
        trade at all: its own live payload read at 2026-09-10 04:48 UTC carried
        ``last_trade_time`` ``2026-09-09T15:59:59``.

        Measured on the 2026-09-03 capture with :class:`tbot.ops.health.SourceHealth`
        (``expected_gap_s=900``, so DEAD past 4,500s)::

            mid-session 09:50 ET   stamp   1,009s -> healthy   age 60s -> healthy
            pre-market  08:00 ET   stamp  80,809s -> DEAD      age 60s -> healthy
            at the open 09:31 ET   stamp  86,269s -> DEAD      age 60s -> healthy

        ``cboe_delayed`` is a *critical* source, a dead critical source returns
        ``L2_DEFENSIVE``, and ``L2`` refuses ``may_open``. So without this
        property, every cycle between 16:00 ET and 09:45 ET in which Cboe wins
        the router would forbid opening a position -- including the first
        fifteen minutes of the session, which is when Cboe wins most (4,704
        contracts against Nasdaq's 154 just after the open). On a 13:00 half
        day, of which 2026 has two, the stamp freezes three and a half hours
        earlier and the window opens with it.

        ``None`` here is not a claim that the source is stale; it means *this
        clock says nothing about liveness*, and the caller's request-age
        fallback -- the conservative reading -- applies instead.
        """
        if self.underlying_realtime is False:
            return None
        return self.underlying_last_ts

    @property
    def data_age_s(self) -> float:
        """Age of the data, measured where possible and assumed where not.

        Clamped at zero. Measured live on 2026-09-04, Cboe returned a snapshot
        timestamp 26 seconds *ahead* of this machine's clock, which produced an
        age of -26s. Nothing downstream expects a negative age: a staleness
        penalty scaled by it would have *rewarded* the stale quote, and a
        freshness check would have passed data whose true age was unknown.
        Clock skew between a vendor and this machine is normal and is not
        evidence that data is fresher than now.
        """
        measured = (self.ingest_ts - self.snapshot_ts).total_seconds()
        age = measured if self.publisher_stamped else measured + self.assumed_delay_s
        return max(0.0, age)

    @property
    def priced_age_s(self) -> float | None:
        """How old this book is by the instant its greeks were priced at.

        ``None`` where nobody here solved anything -- Cboe publishes its own
        greeks -- or where the row predates :attr:`greeks_solved_at`. Not a
        substitute for :attr:`data_age_s`: that one is what the SOURCE declares
        about the book, and this one is what THIS TREE concluded about when its
        quotes can have been struck, from the exchange calendar.

        **The two disagreed, and the one that gates trading was the wrong
        one.** ``data_age_s`` is ``(ingest_ts - snapshot_ts) +
        assumed_delay_s``, which on a Nasdaq book nobody stamps is a flat
        900.0 -- exactly 900.0 on all 1,542,182 ``nasdaq_chain`` rows of the
        recorded option book, read-only 2026-09-21T02:26Z, no other value present --
        while ``quotes_struck_at`` had just established on the same rows that
        **78.9%** of them were struck at a session close hours or days before
        ingest, the widest measured gap being **35.6 hours**. Two fields of one
        snapshot, disagreeing about the same book by a day and a half.

        This is the number :meth:`quote_age_for` takes the worse of, so
        ``r9_quote_freshness`` reads the book's real age rather than a
        constant. It may only ever RAISE the age: the struck instant is never
        after the ingest instant.

        What it does NOT do, stated rather than left to be discovered: it does
        not move ``data_age_s`` itself, so the router's own ceiling, the
        dashboard's "chain N ago" and ``assess_data``'s staleness penalty still
        read the declared 900. Moving that number changes which SOURCE is
        chosen out of session, which is a different decision from whether an
        ORDER may be written, and it belongs with ``_age_at_least_s`` and the
        session-aware staleness work rather than here. The disagreement is
        narrowed to display, and named, instead of being left on the gate.
        """
        if self.greeks_solved_at is None:
            return None
        return max(0.0, (self.ingest_ts
                         - self.greeks_solved_at).total_seconds())

    @property
    def age_is_measured(self) -> bool:
        return self.publisher_stamped

    # ------------------------------------------------- measured, per contract
    @property
    def stamped_quotes(self) -> list[OptionQuote]:
        """Quotes a venue stamped, which is never all of them on an overlaid
        book and may be all of the quotable ones on a primary book that
        stamps its own rows.

        The 20-symbol cap on the *overlay* is what makes "never all of them"
        permanent there: 2,212 contracts is 111 requests a cycle at 25.6
        seconds of a 60-second budget, so the overlay covers the contracts
        under consideration and the rest of the book keeps its assumed age. A
        primary source that stamps every row it answers about -- there is one
        in this tree, ``webull_chain`` -- has no such ceiling: its hot band is
        asked every cycle (a cycle that answers under 90% of it ships no book
        at all), and this property is how a caller tells "every row I have
        was measured" from "twenty of two thousand were".
        """
        return [q for q in self.quotes if q.quoted_at is not None]

    @property
    def measured_age_contracts(self) -> int:
        return sum(1 for q in self.quotes if q.quoted_at is not None)

    @property
    def measured_age_s(self) -> float | None:
        """The **oldest** venue-stamped age in this book, or ``None``.

        The oldest rather than the median, and that choice is the conservative
        one for a measurement that covers a sample. It is the only summary that
        cannot claim, on the strength of twenty rows, that the book is fresher
        than it is; and freshness claimed from a sample is the failure this
        repository has already paid for twice -- Cboe's file header read as a
        price stamp, and an HTTP 200 read as health.

        Measured against ``ingest_ts``, the same clock ``data_age_s`` uses, so
        the two numbers are comparable and a caller can take the worse.
        """
        ages = [q.measured_age_s(self.ingest_ts) for q in self.quotes
                if q.quoted_at is not None]
        return max(ages) if ages else None

    def quote_age_for(self, *quotes: OptionQuote,
                      band: TradeableBand | None = None,
                      unstamped_scope: str = UNSTAMPED_BAND) -> float:
        """The age a **per-order** risk gate should read for these contracts.

        ``data_age_s`` is what the source declares about the *book*: on the
        live store it is exactly 900 on all 5,417 ``nasdaq_chain`` rows, with
        ``age_is_measured`` 0 on all 6,159 of its snapshots (queried read-only
        2026-09-19T19:35Z; the census and its scope are written out in full at
        :attr:`tbot.compute.confidence.DataAccuracy.staleness_is_measured`).
        ``r9_quote_freshness`` gates on exactly
        that number, so the gate has never in its life had a measurement to
        read -- it has been comparing one constant against another.

        This is the number it should read instead, and it is a **worse-of**,
        for the same reason :attr:`measured_age_s` is the oldest rather than
        the median. A second venue stamping *this contract* 40 minutes old is
        evidence about the very row an order is about to be written against; a
        second venue stamping it 60 seconds old says nothing about the book's
        own bid and ask, which came from somewhere else and are still as old as
        that source says. So the measurement may raise the age and may never
        lower it.

        Per contract rather than per book, deliberately: the overlay stamps the
        exact contracts under consideration, and the whole point of a hard gate
        is that it asks about the thing being bought. Falls straight back to
        ``data_age_s`` for every row nobody stamped, which today is all of them.

        A third input joined the worse-of on 2026-09-20: :attr:`priced_age_s`,
        the age of the instant this tree priced the book's greeks at. It is
        there because ``quotes_struck_at`` made ``greeks_solved_at`` a real
        statement about when the quotes were struck, and a snapshot must not
        say "priced at Thursday's close" and "900 seconds old" at once.

        **Measured blast radius**, replayed over 1,542,182 recorded Nasdaq
        rows read-only at 2026-09-21T02:26Z: 1,217,326 of them (78.9%) get an older age,
        up to 35.6 hours.
        Almost none of that reaches a decision -- ``r13_session_gate`` already
        refuses every order outside 09:30-16:00, so of the 324,856 rows in a
        snapshot R13 would pass at all, exactly **238** change, across **9
        snapshots on 2 days**, and 145 of those are in the traded band. All 238
        are inside open+0-15m, where the age goes from 900s to 17.5-17.8 hours
        and R9's 1,200s ceiling then refuses them.

        That 9-snapshot population is thin and is named as thin: see
        :func:`tbot.data.nasdaq_chain.quotes_struck_at`, which will not call it
        a finding either. It is not offered as a statistic. It is offered as
        the arithmetic consequence of the clamp already shipping: if the book
        in that window is last session's -- and this tree now prices it as
        though it were -- then it is 17.5 hours old, and saying 900 seconds is
        the silent optimistic assumption. Keeping one and rejecting the other
        would leave the snapshot arguing with itself.

        **A row nobody stamped is not fresher than a row somebody did.** On a
        primary book that stamps its own rows (``age_basis`` is set, as
        ``webull_chain`` does) ``data_age_s`` is the MEDIAN stamp, so an
        unstamped row used to read the typical row's age -- fresher than a row
        stamped three hours ago sitting beside it -- and ``r9_quote_freshness``
        passed an entry on an age nobody had measured (DATA-AGE F1, the blind
        audit of 2026-10-13, confirmed by an independent refuter and reachable
        only on a quotable row the vendor answered without a ``quote_time``,
        which no capture on record shows). An unknown is aged at the oldest
        stamp among the rows beside it: the one conservative, finite reading
        (a sentinel such as ``inf`` is not JSON, and the trail gate turns it
        into ``None``). The condition is the shape of the book, not the row:
        with no stamp anywhere (a declared-delay fallback) there is no oldest
        known to read, and a book that never stamps its rows (``age_basis`` is
        ``None`` -- Nasdaq, Cboe, Yahoo, and an overlay that stamps a few
        contracts) keeps the worse-of above exactly as it was.

        **"Beside it" is the row's own tradeable band, not the whole book**
        (DATA-AGE-BAND, the follow-up to F1 that the independent verifier
        asked for as its decision 4.1). The first reading took the oldest
        stamp over every row, warm-sweep wings included, which are retained up
        to ``WARM_MAX_AGE_S`` (900 s) beside hot rows a few seconds old. Against
        R9's 300 s entry limit that WOULD refuse an unstamped row on **92.0 %**
        of in-session cycles -- against **0.15 %** when aged at the oldest HOT
        stamp -- because of a far-out-of-the-money row nobody can buy (the
        verifier's measurement over 2,688 recorded snapshots of 11 sessions,
        read-only, with "hot" approximated as |delta| 0.06-0.70, dte <= 45; not
        re-measured on this exact band). It is unreachable on the record today
        (0 unstamped rows in 1.6 million) and harsh when it fires. That is the
        mistake :func:`tbot.compute.confidence.assess_data` already fixed for
        the data score ("a warm-sweep wing row nobody can buy must not age the
        whole book", G3), and the same predicate answers it here:
        :class:`~tbot.compute.confidence.TradeableBand`, the delta window
        ``single_leg_delta_min``/``max`` and the tenor window ``TENOR_FLOOR_DTE``
        to ``max_dte`` that the funnel, the drive and R4 read -- never a second
        copy of it. ``band`` is that object when a caller holds the operator's
        tuned one; ``None`` is the shipped configuration, read when needed
        (``confidence`` imports this module, so not at import), exactly as
        ``assess_data(band=None)`` reads it.

        So an unstamped row is aged at the **oldest stamp among the stamped
        rows inside its own band**, never fresher than it, still worse-of with
        the book's age. It falls back to the WHOLE book's oldest stamp -- the
        reading it had before this change, and never younger than the band's,
        because the band is a subset -- when it has no band to be judged in: a
        delta nobody solved (NaN, or the zero a failed solve writes), a
        contract outside the delta or tenor window, a market date that cannot
        be established, or a band holding no stamped row at all. An unknown
        is never fresher than the oldest known. A book with no unstamped row
        never reaches this branch, and reads what it always read.

        **``unstamped_scope`` says which decision the age feeds, and it is
        keyword-only so a call site reads as intent.** ``"band"`` (the default)
        is the reading above, for an ENTRY: the drive's and the desk's
        order intents (R9), the funnel. ``"whole_book"`` is what DATA-AGE F1
        shipped -- the oldest stamp over the whole book, wings included -- for
        anything that feeds a SELL: the trail's ``quote_age_s``, the
        quick-profit tier's "fresh, printed bid" gate, the stop and target
        marks, a research replay that mirrors the live exit ladder. An exit may
        not act on an age INFERRED from neighbours: CLAUDE.md section 4 has the
        quick-profit tier selling only off a fresh, printed bid, and section 2
        has an unknown take the conservative reading. The two scopes agree on
        every book with no unstamped row (and on a stamped row always).

        A value that is neither is read as ``"whole_book"``, never as the
        band, and never raises: this gate sits inside the exit stage, where a
        raise skips the position's STOP for the cycle, and a mistyped scope
        must fail on the side that refuses.
        ``test_every_exit_in_the_tree_reads_the_whole_book_age_of_an_unstamped_row``
        fails the build when an exit-side call site does not say so.
        """
        age = self.data_age_s
        priced = self.priced_age_s
        if priced is not None and priced > age:
            age = priced
        # Anything but the band is the whole book: the conservative side.
        read_band = unstamped_scope == UNSTAMPED_BAND
        if not read_band and unstamped_scope != UNSTAMPED_WHOLE_BOOK:
            _log_unknown_scope_once(unstamped_scope)
        # The unknown-row reader, built at most once and only for a row that
        # needs it: a book with no unstamped row never constructs it, which is
        # what keeps every recorded book byte-identical.
        unknown: _UnstampedAge | None = None
        whole_book_oldest: float | None = None
        whole_book_read = False
        for q in quotes:
            measured = q.measured_age_s(self.ingest_ts)
            if measured is None and self.age_basis is not None:
                if read_band:
                    if unknown is None:
                        unknown = _UnstampedAge(self, band)
                    measured = unknown.age_of(q)
                else:
                    if not whole_book_read:
                        whole_book_oldest = self.measured_age_s
                        whole_book_read = True
                    measured = whole_book_oldest
            if measured is not None and measured > age:
                age = measured
        return age

    @property
    def overlaid_contracts(self) -> int:
        """Rows carrying at least one value from a second source."""
        return sum(1 for q in self.quotes if q.field_sources)

    def quotable(self) -> list[OptionQuote]:
        """Quotes with a usable two-sided market."""
        return [q for q in self.quotes if q.mid is not None]

    def usable_for_gex(self) -> list[OptionQuote]:
        """Rows whose vendor gamma and open interest can be used directly.

        Deep in-the-money and illiquid rows carry ``gamma=0``; including them
        contributes nothing and hides how much of the book is actually covered.
        """
        return [q for q in self.quotes if q.gamma > 0 and q.open_interest > 0]

    def usable_for_repricing(self) -> list[OptionQuote]:
        """Rows whose implied volatility can seed a Black-Scholes recomputation.

        A zero implied volatility divides by zero in the gamma formula (EC-29),
        so those rows are excluded from anything that recomputes rather than
        reads the vendor value.
        """
        return [q for q in self.quotes if q.iv > 0 and q.mid is not None]

    def expiries(self) -> list[dt.date]:
        return sorted({q.expiry for q in self.quotes})


_BAND_UNREADABLE_LOGGED = False
"""Whether the "the tradeable band could not be applied" warning has been written
once this process. The path is reached only by an unstamped row, which no
recorded capture contains, so one line is evidence and a line per row per cycle
would be noise."""

_UNKNOWN_SCOPES_LOGGED: set[str] = set()
"""Scope values already warned about, so a mistyped one on an exit path that runs
every cycle for every held position is one line, not one per call."""


def _log_unknown_scope_once(scope: object) -> None:
    key = repr(scope)
    if key in _UNKNOWN_SCOPES_LOGGED or len(_UNKNOWN_SCOPES_LOGGED) >= 8:
        return
    _UNKNOWN_SCOPES_LOGGED.add(key)
    log.warning("quote_age_for was given unstamped_scope=%s, which is neither "
                "%r nor %r; it is read as the whole book, the conservative side",
                key, UNSTAMPED_BAND, UNSTAMPED_WHOLE_BOOK)


class _UnstampedAge:
    """The age of the rows a self-stamping book did not stamp, read over each
    row's own tradeable band. DATA-AGE-BAND.

    Built by :meth:`ChainSnapshot.quote_age_for` at most once per call and only
    when that call holds an unstamped row, so a book with none never pays for it
    and never changes. It memoises the two answers a call can need -- the oldest
    stamp inside the band and the oldest stamp in the whole book -- so a call
    that asks about several unstamped rows walks the book once.

    **Conservative at every step, and finite.** An unknown row reads:

    * the oldest stamp among the STAMPED rows inside its own band, when the row
      is inside the band and the band holds one;
    * otherwise the whole book's oldest stamp (``None`` when nothing is stamped,
      which the caller leaves at the book's own age).

    The band is :class:`tbot.compute.confidence.TradeableBand` and nothing
    here restates it; the market date is the one ``assess_data`` applies it on
    (``market_date(snapshot_ts)``, Eastern, never UTC). Anything that stops the
    band being applied -- an import that fails, a snapshot with no usable time,
    a row whose delta or expiry will not compare -- is answered by the whole
    book, never by a fresher figure and never by an exception: a cycle never
    raises, and "I could not place this row" is not "this row is fresh".
    """

    __slots__ = ("_asof", "_band", "_band_oldest", "_band_read", "_book_oldest",
                 "_book_read", "_ready", "_snap")

    def __init__(self, snap: ChainSnapshot, band: TradeableBand | None) -> None:
        self._snap = snap
        self._band = band
        self._asof: dt.date | None = None
        self._ready = False
        self._band_oldest: float | None = None
        self._band_read = False
        self._book_oldest: float | None = None
        self._book_read = False

    def _resolve(self) -> bool:
        """Whether the band can be applied; settles ``band`` and ``asof`` once."""
        global _BAND_UNREADABLE_LOGGED
        if self._ready:
            return self._band is not None
        self._ready = True
        try:
            if self._band is None:
                # Here and not at the top of the module: `confidence` imports
                # this module for `ChainSnapshot`. Read at call time, so a band
                # the operator tuned into the module is the one used.
                from tbot.compute import confidence
                self._band = confidence.DEFAULT_BAND
            self._asof = market_date(self._snap.snapshot_ts)
        except Exception as exc:           # a calendar failure is not a band
            self._band = None
            if not _BAND_UNREADABLE_LOGGED:
                _BAND_UNREADABLE_LOGGED = True
                log.warning(
                    "an unstamped option row is being aged over the whole book "
                    "because the tradeable band could not be applied: %s: %s",
                    type(exc).__name__, exc)
        return self._band is not None

    def _holds(self, row: OptionQuote) -> bool:
        """Whether ``row`` is inside the band. ``False`` for anything unknown:
        a NaN delta compares false on both ends, and a value that will not
        compare at all is not a row that can be placed."""
        if not self._resolve():
            return False
        try:
            return bool(self._band.holds(row, self._asof))   # type: ignore[union-attr,arg-type]
        except Exception:
            return False

    def _oldest_in_band(self) -> float | None:
        if not self._band_read:
            self._band_read = True
            ages = [q.measured_age_s(self._snap.ingest_ts)
                    for q in self._snap.quotes
                    if q.quoted_at is not None and self._holds(q)]
            self._band_oldest = max(ages) if ages else None
        return self._band_oldest

    def _oldest_in_book(self) -> float | None:
        if not self._book_read:
            self._book_read = True
            self._book_oldest = self._snap.measured_age_s
        return self._book_oldest

    def age_of(self, row: OptionQuote) -> float | None:
        """The age an unstamped ``row`` reads, or ``None`` with no stamp anywhere."""
        if self._holds(row):
            in_band = self._oldest_in_band()
            if in_band is not None:
                return in_band
        return self._oldest_in_book()


def _f(d: dict[str, Any], key: str) -> float:
    v = d.get(key)
    if v is None or v == "" or v == "--":
        return 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        return 0.0
    # NaN and infinity reach here from a bare `NaN` or `Infinity` token, which
    # `json.loads` accepts by default. Zero is the conservative reading: a zero
    # bid makes `mid` return None, so the row becomes unquotable rather than
    # becoming a number that silently wins every comparison it is tested with.
    return f if math.isfinite(f) else 0.0


def _known(d: dict[str, Any], key: str) -> bool:
    """Whether the source actually published a usable figure for ``key``.

    The mirror of ``_f``: that one chooses the conservative substitute, this one
    records that a substitution happened. A ``NaN`` counts as unpublished rather
    than published, because the zero it becomes is ours and not the vendor's.
    """
    v = d.get(key)
    if v is None or v == "" or v == "--":
        return False
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


CBOE_DELAY_S = 900.0
"""How far behind Cboe's free feed runs, measured rather than assumed.

The endpoint is literally ``cdn.cboe.com/api/global/delayed_quotes/...`` and the
delay is exactly fifteen minutes. Measured on the 2026-09-03 capture: the file's
own header stamp is 09:48:11 ET, the newest ``last_trade_time`` across all 4,216
stamped contracts is 09:33:11 ET, and the underlying's own last trade agrees.
That is a hard cutoff rather than a thin tail -- 175 trades in the 09:30 minute,
168 in 09:31, 430 in 09:32, 355 in 09:33, and **zero in every minute after**,
against a stamp fifteen minutes later.

The header stamp is honest about when the *file* was written. It says nothing
about when the *prices* were true, and `ChainSnapshot` was reading it as though
it did: `publisher_stamped=True` with `assumed_delay_s=0.0` made `data_age_s`
understate the real age by exactly this much, every cycle.

What that bought, all of it wrong:

- The router scored Cboe on a 109-second age when the data was 1,009 seconds
  old, giving 0.853 against a 0.70 bar, so Cboe won the routing before Nasdaq
  was tried. At the honest age it scores 0.591 and does not.
- ``r9_quote_freshness`` gates on ``max_chain_staleness_s`` of 1200. With the
  delay hidden, that tolerance admitted quotes up to 2,100 seconds old.
- The repricer's staleness band ran on 1.8 minutes instead of 16.8 -- 9.3x too
  narrow.
- Every archived ``chain_summary`` row recorded a freshness that was not true,
  so the stored history cannot be used to check any of this after the fact.

Marked ``publisher_stamped=False`` deliberately: we have a measurement of when
the file was written, not of when its contents were true, and the router says
"age assumed" for exactly this case. Claiming otherwise is the "a 200 response
is not health" mistake in a different costume.

**The same delay covers the underlying, and that is the whole reason a Cboe
cycle can never be mark-corrected.** ``data.current_price`` looks like a live
stock price and is not. Measured three independent ways on the 2026-09-03
capture, which is a 4.4% day with a $7.82 range, so a genuinely live price would
have had somewhere to be:

1. ``data.last_trade_time`` is ``2026-09-03T09:33:11`` Eastern against a file
   ``timestamp`` of 09:48:11 Eastern -- **exactly 900 seconds**, the book's own
   delay to the second.
2. That stamp is byte-identical to the newest ``last_trade_time`` across all
   4,216 stamped contracts in the same file. The stock and the option book share
   one cutoff; there is no second, fresher clock in this payload.
3. Put-call parity read back out of the delayed book implies a spot of
   **372.8061** against a ``current_price`` of **372.805** -- $0.0011 apart. A
   price fifteen minutes ahead of the book it is quoted beside cannot agree with
   that book to a tenth of a cent on a day the stock moved $7.82.

So ``underlying_realtime=False``, and ``parse_cboe`` says so rather than leaving
the caller to find out by getting nothing back. Note also that ``spot`` and
``underlying_last`` are then *the same number*, which makes freshmark's move
identically zero and its correction structurally inert on this source -- proved
by test rather than asserted here.

``data.close`` is deliberately not read as an underlying print. Intraday it
mirrors ``current_price`` (both 372.805 in the capture above), but measured
overnight at 2026-09-10 04:48:24 UTC it is the *prior official close* -- ``close``
367.81 and ``prev_day_close`` 367.81, identical, while ``current_price`` stood at
367.2242. Reading it as "the stock's last trade" would invent a print at one end
of the session and copy one at the other.
"""


def _underlying_price(data: dict[str, Any]) -> float | None:
    """Cboe's own last print for the stock, or ``None``. Never a zero standing in.

    Deliberately not ``_f``. ``_f`` substitutes a conservative zero because a
    zero *quote* makes a row unquotable, which is the safe direction for a
    contract. A zero *underlying* is not safe in the same way: measured in
    :func:`tbot.compute.freshmark._usable`, a book spot of zero against a live
    370 turns a $5.00 mid into $190.00 -- $18,500 on one contract -- because the
    move it computes is the entire price of the stock. Absent stays absent here.

    ``NaN`` is included in that. Python's ``json`` module parses a bare ``NaN``
    token by default, and the old ``float(current_price or close or 0.0)`` let
    it straight through: ``nan`` is truthy, so the fallback to ``close`` never
    fired and the snapshot carried ``spot=nan``. Every guard written as a
    comparison passes a NaN.
    """
    v = data.get("current_price")
    if v is None or v == "" or v == "--":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f <= 0.0:
        return None
    return f


_MIDNIGHT = dt.time(0, 0, 0)
"""Hoisted because this is now a per-row comparison.

``_last_trade_ts`` used to run once per payload and now runs once per contract
-- 4,720 times on the captured book -- so constructing the same time object
inside the loop is 4,720 allocations to compare against a constant.
"""


def _last_trade_ts(d: dict[str, Any], tz: dt.tzinfo) -> dt.datetime | None:
    """A ``last_trade_time``, zone made explicit, or ``None`` when unstated.

    Called for two different objects that carry the field under the same name
    and the same rules: ``data`` (the *underlying's* print) and each row of
    ``data.options`` (that *contract's* print). One function rather than two
    because every refusal below applies identically to both, and a second copy
    is how the two drift until one of them relabels an offset again.

    ``last_trade_time`` is US Eastern wall clock with no suffix, while the
    file-level ``timestamp`` beside it is UTC with no suffix (EC-33). The two
    are four hours apart in the same file and neither says so, which is why the
    zone is attached here rather than anywhere downstream.

    Two refusals, each after a mistake this repository has already paid for:

    * **A date with no time is not a moment.** Nasdaq's line goes date-only
      outside the session -- ``LAST TRADE: $367.81 (AS OF SEP 9, 2026)`` -- and
      stamping that midnight produced 178 marks reporting an effective age of
      0.0 seconds. Reading a bare ``2026-09-09`` as 00:00 Eastern would invent
      sixteen hours of precision the vendor did not publish, so it stays unknown.
      ``"2026-09-09T00:00:00"`` is the same date wearing a time, and used to
      slip past a guard that only looked for a colon. US equities do not print
      at midnight Eastern -- the session runs 04:00 to 20:00 -- so an exact
      midnight stamp is a date-only value that has been formatted, and it is
      refused for the reason the bare date is.
    * **An offset is converted, never relabelled.** ``.replace(tzinfo=...)`` on a
      stamp that already carries ``-04:00`` rewrites the instant by four hours.
      The file timestamp above learned this; the same trap is here.
    """
    raw = d.get("last_trade_time")
    if not isinstance(raw, str) or ":" not in raw:
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.time() == _MIDNIGHT:
        # A date that has been formatted as a moment is still a date. Checked
        # on the vendor's own wall clock, before any conversion, because that
        # is the clock the string was written in.
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ET)
    return parsed.astimezone(tz)


def parse_cboe(
    payload: str | bytes | dict,
    *,
    ingest_ts: dt.datetime,
    asof: dt.date | None = None,
    tz: dt.timezone = dt.UTC,
) -> ChainSnapshot:
    """Parse the Cboe delayed-quotes JSON.

    The file's ``timestamp`` field carries no zone suffix and is UTC, while
    ``last_trade_time`` in the same file is US Eastern (EC-33). Both are read --
    the former dates the file, the latter dates the *underlying's* print -- and
    each is given its own zone explicitly.

    The 4,216 stamped **per-contract** trade times are read too, onto
    :attr:`OptionQuote.last_trade_at`, and they are still not used to price
    anything: they date individual trades, not the quotes the bot prices from,
    which is the distinction that keeps them out of ``snapshot_ts``. They are
    kept because the record needs them. ``last`` without a stamp is a number
    with no age, and on this book the stamps run *weeks* back -- so a study
    reading a recorded ``last`` has no way to tell a price struck a minute ago
    from one struck in August unless the stamp travels with it.

    Measured cost of reading them, with that one call stubbed out to isolate
    it: **3.7 ms** over all 4,720 rows, taking the parse from 20.9 ms to
    24.6 ms. Against the 15-second ingest deadline this stage runs inside that
    is **0.025%** of the budget, for the only per-contract clock in the payload.

    Contracts that expired before ``asof`` are dropped, because the vendor file
    keeps them until the next-day roll (EC-28).
    """
    if ingest_ts.tzinfo is None:
        # A naive ingest_ts used to parse the whole 4,720-quote file happily and
        # then raise TypeError on the first `data_age_s` access, far from the
        # caller that supplied it. A naive datetime is an error here, not a
        # default-to-UTC.
        raise ValueError("ingest_ts must be timezone-aware")
    if isinstance(payload, (str, bytes)):
        payload = json.loads(payload)
    data = payload["data"]
    raw_ts = payload["timestamp"]
    parsed_ts = dt.datetime.fromisoformat(raw_ts)
    # `.replace(tzinfo=...)` *relabels* a timestamp; it does not convert it. On
    # the zone-less stamp Cboe sends today the two are the same, but the moment
    # the vendor adds an offset -- "09:48:11-04:00" for the same instant -- a
    # replace would rewrite it to 09:48:11 UTC and report an age four hours and
    # 109 seconds too large. Against a 1200-second tolerance that discards the
    # chain every cycle, for a reason nothing would have surfaced.
    snapshot_ts = (parsed_ts.replace(tzinfo=tz) if parsed_ts.tzinfo is None
                   else parsed_ts.astimezone(tz))
    if asof is None:
        # The market's date is Eastern. `snapshot_ts.date()` is the UTC date,
        # which after 20:00 ET is already tomorrow -- and the expiry filter below
        # then drops every contract expiring today. Measured on the 2026-09-03
        # capture re-stamped to 20:05 ET: 4,720 quotes fell to 4,450, exactly the
        # 270 contracts of that day's expiry, silently.
        asof = market_date(snapshot_ts)

    # One read of `current_price`, used for both the book's spot and the stock's
    # own print, because on this source they are the same number by
    # construction -- see CBOE_DELAY_S. Reading it twice with two different
    # notions of missing is how the two silently drift apart.
    underlying_last = _underlying_price(data)
    underlying_last_ts = _last_trade_ts(data, tz)
    # `close` remains the fallback for `spot` alone. It is a usable stand-in for
    # "where the stock is" when the vendor omits the live field, and it is not a
    # *print*, so it never reaches `underlying_last`.
    spot = underlying_last if underlying_last is not None else _f(data, "close")
    if not (math.isfinite(spot) and spot > 0.0):
        # Refused here, where the zero is made, and not "downstream by name" as
        # this comment used to promise: only `freshmark._usable` ever did.
        # `_f` flattens an absent close to 0.0, and measured on the 2026-09-03
        # capture with both fields removed that shipped 4,720 quotes at
        # spot=0.0 into `build_view`, which raised ZeroDivisionError in
        # `repricer.build_surface` -- every cycle that book won, no entry could
        # be proposed. `contracts.py` and `history.py` divide by the spot too.
        # A chain with no price for the stock prices nothing. The router
        # already records a source's exception as that source's failure and
        # moves on, and `fetch_chain`'s replay branch turns it into
        # SourceNotDue, so this never reaches the cycle.
        raise ValueError(
            "cboe payload carries no usable spot: neither current_price nor "
            f"close is a positive price (close={data.get('close')!r})")
    if underlying_last is None:
        # Rare enough to be worth a line each time rather than a counter: it has
        # not been observed on this feed, and if it starts happening the payload
        # has changed shape.
        log.info("cboe payload carries no usable current_price; spot falls back "
                 "to close=%.4f and the underlying print is unknown, not zero",
                 spot)
    quotes: list[OptionQuote] = []
    for row in data.get("options", []):
        # One malformed row costs one row. `{"option": null}` used to reach
        # `_squeeze` as None and raise AttributeError past the `except
        # ValueError` below, out of the parser -- discarding the 4,700 good
        # rows beside it and recording a Cboe failure every cycle the row
        # persisted, which is three cycles from the only armed chain source
        # being declared DEAD.
        if not isinstance(row, dict):
            continue
        sym = row.get("option", "")
        if not isinstance(sym, str):
            continue
        try:
            root, expiry, right, strike = parse_occ_symbol(sym)
        except ValueError:
            continue
        if expiry < asof:
            continue
        quotes.append(
            OptionQuote(
                # The one canonical spelling, not the vendor's raw string.
                # `_squeeze` lets the space-padded 21-character form *parse*,
                # but storing it padded would name a different contract from
                # every Portfolio key and ledger row above this adapter (see
                # `occ_symbol`). The squeezed string is exactly what the
                # pattern matched, so on the unpadded form Cboe sends today it
                # is the vendor's own string, character for character.
                occ_symbol=_squeeze(sym),
                root=root,
                expiry=expiry,
                right=right,
                strike=strike,
                bid=_f(row, "bid"),
                ask=_f(row, "ask"),
                # None when unpublished, never `_f`'s zero: a size of zero is
                # a displayed market nobody is on, and the simulator caps a
                # fill at it. `sizes_known` reads None, and the quote overlay
                # refills only a None -- so a zero here was an unknown that
                # looked measured and that nothing downstream would repair.
                # A published zero (215 rows of the capture) stays zero.
                bid_size=_f(row, "bid_size") if _known(row, "bid_size") else None,
                ask_size=_f(row, "ask_size") if _known(row, "ask_size") else None,
                last=_f(row, "last_trade_price"),
                volume=_f(row, "volume"),
                open_interest=_f(row, "open_interest"),
                volume_known=_known(row, "volume"),
                open_interest_known=_known(row, "open_interest"),
                iv=_f(row, "iv"),
                # Cboe publishes an implied volatility and a vega on every row
                # of the captured 4,720-row book, so these are True in practice
                # -- which is exactly why they were never written down, and why
                # an absent one would have read as a measurement the day the
                # payload changed shape. The same `_known` mirror the volume
                # and open interest above already use.
                iv_known=_known(row, "iv"),
                delta=_f(row, "delta"),
                gamma=_f(row, "gamma"),
                # An unpublished delta, gamma or theta still becomes `_f`'s
                # conservative 0.0 with nothing marking it as a substitute. A
                # flag set here and read nowhere would only repeat the unread
                # `iv_known`; it belongs with its readers -- the option-book
                # column, the reflection dicts, the overlay's restore -- none of
                # which is in this parser. A zero delta falls out of every
                # band, so no trade moves on it meanwhile.
                theta=_f(row, "theta"),
                vega=_f(row, "vega"),
                vega_known=_known(row, "vega"),
                # The same parser the underlying's print goes through, so a
                # contract stamp cannot pick up a different zone, a different
                # midnight rule or a different notion of missing from the
                # stamp twelve lines above it in the same file.
                last_trade_at=_last_trade_ts(row, tz),
            )
        )
    return ChainSnapshot(
        source="cboe_delayed",
        snapshot_ts=snapshot_ts,
        ingest_ts=ingest_ts,
        spot=spot,
        quotes=quotes,
        publisher_stamped=False,
        assumed_delay_s=CBOE_DELAY_S,
        underlying_last=underlying_last,
        underlying_last_ts=underlying_last_ts,
        # Measured, not assumed: this print shares the option book's own 900s
        # cutoff. See CBOE_DELAY_S for the three measurements. This is what
        # makes `correction_available` False and gives the dashboard something
        # to say on a Cboe cycle other than nothing.
        underlying_realtime=False,
        # Cboe publishes implied volatility and all four greeks; every one of
        # them is stored exactly as sent and none is computed here.
        greeks_source="vendor",
    )
