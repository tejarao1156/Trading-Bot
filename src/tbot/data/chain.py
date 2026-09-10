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
import math
import re
from dataclasses import dataclass, field
from typing import Any

from tbot.compute.timeto import market_date

__all__ = ["ChainSnapshot", "OptionQuote", "parse_cboe", "parse_occ_symbol"]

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

    # ---- derived, and deliberately not stored twice ----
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
    def age_is_measured(self) -> bool:
        return self.publisher_stamped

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
"""


def parse_cboe(
    payload: str | bytes | dict,
    *,
    ingest_ts: dt.datetime,
    asof: dt.date | None = None,
    tz: dt.timezone = dt.UTC,
) -> ChainSnapshot:
    """Parse the Cboe delayed-quotes JSON.

    The file's ``timestamp`` field carries no zone suffix and is UTC, while
    ``last_trade_time`` in the same file is US Eastern (EC-33). Only the former
    is used here; per-contract trade times are ignored rather than guessed.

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

    spot = float(data.get("current_price") or data.get("close") or 0.0)
    quotes: list[OptionQuote] = []
    for row in data.get("options", []):
        sym = row.get("option", "")
        try:
            root, expiry, right, strike = parse_occ_symbol(sym)
        except ValueError:
            continue
        if expiry < asof:
            continue
        quotes.append(
            OptionQuote(
                occ_symbol=sym,
                root=root,
                expiry=expiry,
                right=right,
                strike=strike,
                bid=_f(row, "bid"),
                ask=_f(row, "ask"),
                bid_size=_f(row, "bid_size"),
                ask_size=_f(row, "ask_size"),
                last=_f(row, "last_trade_price"),
                volume=_f(row, "volume"),
                open_interest=_f(row, "open_interest"),
                volume_known=_known(row, "volume"),
                open_interest_known=_known(row, "open_interest"),
                iv=_f(row, "iv"),
                delta=_f(row, "delta"),
                gamma=_f(row, "gamma"),
                theta=_f(row, "theta"),
                vega=_f(row, "vega"),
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
    )
