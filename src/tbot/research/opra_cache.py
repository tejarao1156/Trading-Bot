"""Recorded OPRA quotes, read off the disk cache and nowhere else.

Three full TSLA option sessions are already on this machine, already paid for,
in ``~/.trading-bot/databento_cache``. This module reads them. It constructs no
client, opens no socket, and imports nothing from :mod:`tbot.data.databento` --
the module that *can* spend money. That separation is the point: arming a spend
is a host action reserved to the operator, and research code must not be one
import away from it. ``test_the_loader_cannot_reach_databento`` fails the build
if this file ever grows such an import.

**The files are not what their extension says.** They are named ``*.bin`` by
:class:`tbot.data.databento.DatabentoClient`'s cache, which stores whatever the
vendor returned under a request fingerprint. What the vendor returned here is
plain CSV, so no vendor SDK is needed and none is installed.

Two schemas are present, told apart by their header row:

``cbbo-1m`` (OPRA.PILLAR, TSLA.OPT) -- one row per contract per minute::

    ts_recv,ts_event,rtype,publisher_id,instrument_id,side,price,size,flags,
    bid_px_00,ask_px_00,bid_sz_00,ask_sz_00,bid_pb_00,ask_pb_00

``ohlcv-1m`` (XNAS.ITCH, TSLA) -- one row per minute of the underlying::

    ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume

**Four encoding traps, each of which returns a plausible wrong answer rather
than an error.** Every one has a regression test named after it.

*Prices are integer 1e-9 fixed point.* ``1030000000`` is ``$1.03``. Read as a
number it is a billion dollars.

*Timestamps are integer nanoseconds since the UNIX epoch, UTC.* Read as seconds
they land in 1970; read as a naive datetime they are an hour wrong twice a year.
Everything this module emits is timezone-aware, and the session a row belongs to
is its **Eastern** date, never its UTC one -- see :func:`tbot.compute.timeto.market_date`.

*Absent is spelled as a maximum, not as a blank.* ``ts_event ==
18446744073709551615`` (UINT64_MAX) and ``price == 9223372036854775807``
(INT64_MAX) both mean "there was none". Taken at face value they are a timestamp
in the year 2554 and a price of $9.2 billion, and both are finite, positive and
sortable, so nothing downstream would object. Measured on the 2026-09-16
12-minute slice: 1,941 rows carry INT64_MAX as the bid.

*An absent side still publishes a size of zero.* The same 1,941 rows all carry
``bid_sz_00 == 0``. That zero does not mean "no contracts offered at the bid",
it means "there is no bid", and reading it as a size is exactly the mistake that
made every order unfillable when Yahoo's absent sizes were read as zero. An
absent price takes its size with it: both become ``None``.

**Provenance.** Every quote this module yields carries ``provenance="recorded"``
and nothing here ever produces a number the vendor did not print. There is no
fallback, no interpolation and no carry-forward: a contract with no two-sided
market in a minute is not tradeable in that minute, and says so by returning
``None`` from :attr:`MinuteQuote.mid` rather than by inventing one.

**What a row's timestamp means.** ``ts_recv`` is the **end** of the one-minute
interval: the file's first row is 13:31:00 UTC for a session that opens at
13:30, and its last is 19:59:00 for a session that closes at 20:00. The bid and
ask are the consolidated BBO as of that instant. ``ts_event``, ``price`` and
``size`` describe the last *trade* in the interval and are absent -- all three
together, on 58.4% of the 1,904,325 rows of 2026-09-11 -- when no trade printed.
That is why ordering is on ``ts_recv``: it is the field that is always there.
"""

from __future__ import annotations

import csv
import datetime as dt
import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from tbot.compute.timeto import market_date

log = logging.getLogger(__name__)

__all__ = [
    "CBBO_HEADER",
    "DEFAULT_CACHE_DIR",
    "OHLCV_HEADER",
    "PRICE_NULL",
    "PRICE_SCALE",
    "TS_NULL",
    "CachedSlice",
    "MinuteQuote",
    "UnderlyingBar",
    "cache_dir",
    "decode_price",
    "decode_size",
    "decode_ts",
    "discover",
    "iter_minute_quotes",
    "iter_minutes",
    "iter_underlying_bars",
    "opra_sessions",
    "underlying_slices",
]

PRICE_NULL = 9223372036854775807
"""INT64_MAX. Databento's spelling of "this field has no value"."""

TS_NULL = 18446744073709551615
"""UINT64_MAX. The same, for a nanosecond timestamp."""

PRICE_SCALE = 1_000_000_000
"""Fixed-point divisor. Integer, so ``1030000000 / PRICE_SCALE`` is exact."""

CBBO_HEADER = (
    "ts_recv,ts_event,rtype,publisher_id,instrument_id,side,price,size,flags,"
    "bid_px_00,ask_px_00,bid_sz_00,ask_sz_00,bid_pb_00,ask_pb_00"
)
OHLCV_HEADER = "ts_event,rtype,publisher_id,instrument_id,open,high,low,close,volume"

DEFAULT_CACHE_DIR = Path.home() / ".trading-bot" / "databento_cache"

_TAIL_BYTES = 8192
"""How much of a file's end to read to find its last row.

A cbbo-1m row is about 120 bytes, so this is ~65 rows: enough that a file always
contains at least one complete line in it, small enough that reading it is free
on a 226MB file.
"""


def cache_dir(env: dict[str, str] | None = None) -> Path:
    """Where the paid-for downloads already are.

    ``TBOT_DATABENTO_CACHE`` overrides, so a test can point this at a fixture
    directory without touching the operator's own.
    """
    src = os.environ if env is None else env
    override = (src.get("TBOT_DATABENTO_CACHE") or "").strip()
    return Path(override) if override else DEFAULT_CACHE_DIR


# ------------------------------------------------------------------ decoding
def decode_price(raw: str | int | None) -> float | None:
    """Dollars, or ``None`` when the vendor printed "absent".

    ``None`` rather than ``0.0``: a contract with no bid is not a contract
    offered at nothing. Every caller here treats ``None`` as "not tradeable this
    minute" and no caller substitutes a number for it.
    """
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value == PRICE_NULL or value <= 0:
        return None
    return value / PRICE_SCALE


def decode_size(raw: str | int | None, *, price: float | None) -> int | None:
    """Contracts at that price, or ``None``.

    ``price`` is required, and that is the whole point. An absent side is
    published as INT64_MAX *with a size of zero beside it*, and the zero is not
    a measurement -- there cannot be zero contracts resting at a price that does
    not exist. So when the price is absent the size is absent too, whatever
    number sits in the column.
    """
    if price is None:
        return None
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def decode_ts(raw: str | int | None) -> dt.datetime | None:
    """A timezone-aware UTC instant, or ``None`` for the absent sentinel.

    Never naive. A naive datetime here would be read as local time by
    ``astimezone`` downstream and put every session four or five hours out.
    """
    if raw is None or raw == "":
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    if value == TS_NULL or value <= 0:
        return None
    return dt.datetime.fromtimestamp(value / 1e9, dt.UTC)


# -------------------------------------------------------------------- rows
@dataclass(frozen=True, slots=True)
class MinuteQuote:
    """One contract's consolidated BBO at the close of one minute.

    ``bid``/``ask`` are ``None`` when that side was absent, and the size beside
    an absent side is ``None`` too. Nothing here is ever filled in.
    """

    instrument_id: int
    minute_close: dt.datetime            # tz-aware UTC, the interval END
    bid: float | None
    ask: float | None
    bid_size: int | None
    ask_size: int | None
    last_trade_price: float | None = None
    last_trade_at: dt.datetime | None = None
    provenance: str = "recorded"

    @property
    def two_sided(self) -> bool:
        return (self.bid is not None and self.ask is not None
                and self.ask >= self.bid)

    @property
    def mid(self) -> float | None:
        """The midpoint, or ``None`` when there is no two-sided market.

        A one-sided or crossed quote has no midpoint. Returning one would be an
        invented price, and the exit rules would then manage a position against
        a number nobody quoted.
        """
        if not self.two_sided:
            return None
        return (self.bid + self.ask) / 2.0          # type: ignore[operator]

    @property
    def spread(self) -> float | None:
        if not self.two_sided:
            return None
        return self.ask - self.bid                   # type: ignore[operator]

    @property
    def spread_fraction(self) -> float | None:
        """Bid-ask as a share of mid -- the number ``max_spread_fraction`` caps."""
        mid, spread = self.mid, self.spread
        if mid is None or spread is None or mid <= 0:
            return None
        return spread / mid

    @property
    def market_date(self) -> dt.date:
        """The session this minute belongs to. Eastern, never UTC."""
        return market_date(self.minute_close)


@dataclass(frozen=True, slots=True)
class UnderlyingBar:
    """One minute of the underlying, from XNAS.ITCH ohlcv-1m.

    ``minute_open`` because an ohlcv row's ``ts_event`` is the **start** of its
    interval -- the opposite of cbbo-1m's ``ts_recv``. The file's first row is
    08:00 UTC, four hours before the regular open, which is what fixes the
    convention: these bars include the pre-market.
    """

    instrument_id: int
    minute_open: dt.datetime             # tz-aware UTC, the interval START
    open: float | None
    high: float | None
    low: float | None
    close: float | None
    volume: int | None
    provenance: str = "recorded"


# --------------------------------------------------------------- discovery
@dataclass(frozen=True, slots=True)
class CachedSlice:
    """One cached download: what it holds, without reading all of it."""

    path: Path
    schema: str                          # "cbbo-1m" | "ohlcv-1m"
    first_ts: dt.datetime
    last_ts: dt.datetime
    size_bytes: int

    @property
    def session_date(self) -> dt.date:
        """The Eastern date of the first row. Never the UTC date."""
        return market_date(self.first_ts)

    @property
    def span_minutes(self) -> float:
        return (self.last_ts - self.first_ts).total_seconds() / 60.0

    def describe(self) -> str:
        return (f"{self.path.name} [{self.schema}] {self.session_date} "
                f"{self.first_ts:%H:%M}-{self.last_ts:%H:%M}Z "
                f"{self.span_minutes:.0f}min {self.size_bytes / 1e6:.1f}MB")


def _classify(header: str) -> str | None:
    head = header.strip()
    if head == CBBO_HEADER:
        return "cbbo-1m"
    if head == OHLCV_HEADER:
        return "ohlcv-1m"
    return None


def _bounds(path: Path, schema: str) -> tuple[dt.datetime, dt.datetime] | None:
    """First and last timestamp, read from the two ends rather than the middle."""
    key = 0                                  # ts_recv for cbbo, ts_event for ohlcv
    with path.open("r", newline="") as fh:
        fh.readline()                        # header
        first_line = fh.readline()
    if not first_line.strip():
        return None
    size = path.stat().st_size
    with path.open("rb") as fh:
        fh.seek(max(0, size - _TAIL_BYTES))
        tail = fh.read().decode("utf-8", "replace")
    lines = [ln for ln in tail.splitlines() if ln.strip()]
    if not lines:
        return None
    first = decode_ts(first_line.split(",")[key])
    last = decode_ts(lines[-1].split(",")[key])
    if first is None or last is None:
        return None
    return first, last


def discover(directory: Path | str | None = None) -> list[CachedSlice]:
    """Every readable cached slice in ``directory``, newest session first.

    A file whose header is neither schema is skipped and logged rather than
    raised on: the cache is the vendor client's, not this module's, and a
    response shape this module does not know about is not a reason for a
    research run to die.
    """
    root = Path(directory) if directory is not None else cache_dir()
    out: list[CachedSlice] = []
    if not root.is_dir():
        return out
    for path in sorted(root.glob("*.bin")):
        try:
            with path.open("r", newline="") as fh:
                header = fh.readline()
            schema = _classify(header)
            if schema is None:
                log.info("opra_cache: %s is not a schema this module reads", path.name)
                continue
            bounds = _bounds(path, schema)
            if bounds is None:
                log.info("opra_cache: %s has no readable timestamps", path.name)
                continue
        except OSError as exc:                      # unreadable file, not a crash
            log.warning("opra_cache: %s unreadable: %s", path.name, exc)
            continue
        out.append(CachedSlice(path=path, schema=schema, first_ts=bounds[0],
                               last_ts=bounds[1], size_bytes=path.stat().st_size))
    return sorted(out, key=lambda s: s.first_ts, reverse=True)


def opra_sessions(directory: Path | str | None = None
                  ) -> dict[dt.date, CachedSlice]:
    """The best OPRA slice for each session date, keyed by its **Eastern** date.

    "Best" is the widest span, and the reason is a trap the cache actually
    contains: two files cover 2026-09-16, one the full 13:31-19:59 session at
    228MB and one a 12-minute 13:31-13:41 subset at 6.7MB. The subset is a
    **prefix of the same rows**, so concatenating them would count every quote
    in the first twelve minutes twice, double the weight of the open in every
    statistic, and look like nothing but a larger sample. One slice per session,
    and the widest wins.

    Widest-wins is only right when every other slice of the day lies inside
    the widest, so two cases are refused -- logged and left out, never raised
    on, because a research run must not die on a cache it did not write:

    * **A slice spanning more than one session.** It is keyed by its first
      row's Eastern date, so a two-day file would be filed under day one and
      replayed beside the single-day file for day two, counting day two twice.
    * **A day whose slices are not nested**, such as separate AM and PM pulls.
      Neither is the session: keeping the wider drops the rest of the day
      without a word, and concatenating them counts any overlap twice.
    """
    by_day: dict[dt.date, list[CachedSlice]] = {}
    for sl in discover(directory):
        if sl.schema != "cbbo-1m":
            continue
        day = sl.session_date
        if market_date(sl.last_ts) != day:
            log.warning("opra_cache: %s spans %s to %s, more than one session; "
                        "refused rather than keyed by its first day and "
                        "counted twice", sl.path.name, day,
                        market_date(sl.last_ts))
            continue
        by_day.setdefault(day, []).append(sl)

    best: dict[dt.date, CachedSlice] = {}
    for day, slices in by_day.items():
        widest = max(slices, key=lambda s: (s.span_minutes, s.size_bytes))
        outside = [s for s in slices
                   if s.first_ts < widest.first_ts or s.last_ts > widest.last_ts]
        if outside:
            log.warning("opra_cache: session %s refused: %s is not inside %s, "
                        "so no one slice is the session", day,
                        ", ".join(s.describe() for s in outside),
                        widest.describe())
            continue
        best[day] = widest
    return dict(sorted(best.items()))


def underlying_slices(directory: Path | str | None = None) -> list[CachedSlice]:
    """Every ohlcv-1m slice, oldest first. These overlap by design, not by error."""
    return sorted((s for s in discover(directory) if s.schema == "ohlcv-1m"),
                  key=lambda s: s.first_ts)


# ---------------------------------------------------------------- streaming
def iter_minute_quotes(path: Path | str) -> Iterator[MinuteQuote]:
    """Stream one cbbo-1m file, row by row.

    A generator over an open file handle, never a list: the three session files
    are 226MB each and 1.9 million rows, and materialising one would cost about
    a gigabyte of Python objects to answer a question that needs one minute at a
    time.

    A row that cannot be decoded is skipped and counted in the log, not raised
    on. One malformed line must not end a replay of 1.9 million good ones.
    """
    bad = 0
    with Path(path).open("r", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if header is None:
            return
        if _classify(",".join(header)) != "cbbo-1m":
            raise ValueError(f"{path} is not a cbbo-1m file")
        idx = {name: i for i, name in enumerate(header)}
        i_ts, i_id = idx["ts_recv"], idx["instrument_id"]
        i_bid, i_ask = idx["bid_px_00"], idx["ask_px_00"]
        i_bsz, i_asz = idx["bid_sz_00"], idx["ask_sz_00"]
        i_tev, i_px = idx["ts_event"], idx["price"]
        for row in reader:
            try:
                minute = decode_ts(row[i_ts])
                if minute is None:
                    bad += 1
                    continue
                bid = decode_price(row[i_bid])
                ask = decode_price(row[i_ask])
                yield MinuteQuote(
                    instrument_id=int(row[i_id]),
                    minute_close=minute,
                    bid=bid,
                    ask=ask,
                    bid_size=decode_size(row[i_bsz], price=bid),
                    ask_size=decode_size(row[i_asz], price=ask),
                    last_trade_price=decode_price(row[i_px]),
                    last_trade_at=decode_ts(row[i_tev]),
                )
            except (IndexError, ValueError):
                bad += 1
    if bad:
        log.warning("opra_cache: %s rows skipped as undecodable in %s", bad, path)


def iter_minutes(path: Path | str) -> Iterator[tuple[dt.datetime, list[MinuteQuote]]]:
    """Stream the same file grouped into whole minutes, in file order.

    Yields ``(minute_close, quotes)``. The grouping is on runs of equal
    ``ts_recv``, which is what the file already is -- 4,982 contracts, then the
    next minute's 4,982 -- so this holds one minute in memory and not a session.

    It does **not** sort. If a file ever arrived out of order the replay would
    see it as a minute that goes backwards, and a replay that silently re-sorted
    its input would be hiding the one thing that would make its fills
    clairvoyant.
    """
    batch: list[MinuteQuote] = []
    current: dt.datetime | None = None
    for quote in iter_minute_quotes(path):
        if current is None:
            current = quote.minute_close
        elif quote.minute_close != current:
            yield current, batch
            current, batch = quote.minute_close, []
        batch.append(quote)
    if current is not None and batch:
        yield current, batch


def iter_underlying_bars(path: Path | str) -> Iterator[UnderlyingBar]:
    """Stream one ohlcv-1m file, row by row."""
    bad = 0
    with Path(path).open("r", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if header is None:
            return
        if _classify(",".join(header)) != "ohlcv-1m":
            raise ValueError(f"{path} is not an ohlcv-1m file")
        idx = {name: i for i, name in enumerate(header)}
        for row in reader:
            try:
                minute = decode_ts(row[idx["ts_event"]])
                if minute is None:
                    bad += 1
                    continue
                volume_raw = row[idx["volume"]]
                yield UnderlyingBar(
                    instrument_id=int(row[idx["instrument_id"]]),
                    minute_open=minute,
                    open=decode_price(row[idx["open"]]),
                    high=decode_price(row[idx["high"]]),
                    low=decode_price(row[idx["low"]]),
                    close=decode_price(row[idx["close"]]),
                    volume=int(volume_raw) if volume_raw not in ("", None) else None,
                )
            except (IndexError, ValueError):
                bad += 1
    if bad:
        log.warning("opra_cache: %s rows skipped as undecodable in %s", bad, path)
