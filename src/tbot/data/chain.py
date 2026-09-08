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
import re
from dataclasses import dataclass, field
from typing import Any

__all__ = ["OptionQuote", "ChainSnapshot", "parse_occ_symbol", "parse_cboe"]

# OCC 21-character symbol: root(6, space-padded) + YYMMDD + C/P + strike(8, x1000)
_OCC_RE = re.compile(r"^(?P<root>[A-Z0-9]{1,6})(?P<yy>\d{2})(?P<mm>\d{2})(?P<dd>\d{2})(?P<right>[CP])(?P<strike>\d{8})$")


def parse_occ_symbol(symbol: str) -> tuple[str, dt.date, str, float]:
    """Return ``(root, expiry, right, strike)`` from an OCC symbol.

    The root matters: after a corporate action the OCC issues a non-standard root
    such as ``TSLA1`` whose deliverable is not 100 shares (EC-20). Callers refuse
    those; this function only reports what it sees.
    """
    m = _OCC_RE.match(symbol.strip())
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

    # ---- derived, and deliberately not stored twice ----
    @property
    def mid(self) -> float | None:
        """Mid price, or ``None`` when the quote is one-sided or crossed.

        A mid built from a zero or crossed quote is a phantom price (EC-39), so
        it is not produced at all rather than produced and flagged.
        """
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
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def parse_cboe(
    payload: str | bytes | dict,
    *,
    ingest_ts: dt.datetime,
    asof: dt.date | None = None,
    tz: dt.timezone = dt.timezone.utc,
) -> ChainSnapshot:
    """Parse the Cboe delayed-quotes JSON.

    The file's ``timestamp`` field carries no zone suffix and is UTC, while
    ``last_trade_time`` in the same file is US Eastern (EC-33). Only the former
    is used here; per-contract trade times are ignored rather than guessed.

    Contracts that expired before ``asof`` are dropped, because the vendor file
    keeps them until the next-day roll (EC-28).
    """
    if isinstance(payload, (str, bytes)):
        payload = json.loads(payload)
    data = payload["data"]
    raw_ts = payload["timestamp"]
    snapshot_ts = dt.datetime.fromisoformat(raw_ts).replace(tzinfo=tz)
    if asof is None:
        asof = snapshot_ts.date()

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
    )
