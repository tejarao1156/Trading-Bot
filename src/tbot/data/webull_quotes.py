"""Webull option quotes -- read-only, and structurally incapable of trading.

**Why this file exists.** No free chain this bot reads publishes quote sizes or
a real quote timestamp. Webull publishes both, on the free tier, before any
subscription.

**Two corrections to the case originally made for this file**, kept because the
first version of this docstring made both mistakes:

*It is NOT why every round trip is a one-lot.* `quantity = 1` is hardcoded in
the live decision path (`compute/decision.py:722`) and deliberately so -- "Size
comes from the threshold being cleared, not from how far above it the score
sits". Quote sizes replace the simulator's `assumed_size_when_unknown` in FILL
modelling, so they make a modelled fill honest; they will not produce a two-lot
until that line changes.

*It does NOT make the chain fresher.* The free tier reports
`delay_minutes: 15` -- 900 seconds, the same delay `nasdaq_chain` already
assumes. What it adds is that the number is MEASURED rather than asserted:
across 5,930 chain snapshots on the live store, `age_is_measured` is 0 on every
single one, and Nasdaq's `data_age_s` is the literal constant 900.0 on all 5,190
of its rows. R9's freshness gate has fired zero times in 1,512 cycles because it
has never had a true number to read. That is the gain -- a real stamp, not a
newer price.

Measured against ``api.sandbox.webull.com`` on 2026-09-18 with the operator's
existing credentials -- one contract, HTTP 200::

    bid 1.40 / ask 1.42     bid_size 1 / ask_size 2
    delta 0.2627  gamma 0.037  theta -0.5023  vega 0.1079  imp_vol 0.2663
    open_interest 3270      quote_time 1789761599000     delay_minutes 15

Against the bot's own chain for the same contract at the same moment: premium
1.41 vs 1.41, open interest 3270 vs 3270, delta 0.2685 vs 0.2627. It agrees, so
it is a credible source rather than a second opinion that needs settling -- and
it carries the two fields the others cannot.

---

**THE SAFETY CONSTRAINT, and it is the whole design.**

The operator's intent is real market data with paper execution. That is sound,
and it is dangerous for one reason that was measured here rather than assumed:

    api.webull.com          HTTP 401 with sandbox keys, and it is the
                            REAL-MONEY TRADING host
    data-api.webull.com     does not respond
    quotes-api.webull.com   does not resolve

An earlier plan recorded ``data-api.webull.com`` as a quotes-only host, so that
production credentials could be confined to somewhere harmless. **That host does
not work.** Production quotes and production orders come from the same endpoint,
so the confinement cannot be done by hostname and must be done in code.

Hence: this class builds ``DataClient`` and nothing else. It imports no
``TradeClient``, defines no ``submit``, ``place``, ``cancel`` or ``preview``, and
holds no account id -- there is no account for an order to be placed against.
``test_webull_quotes.py`` asserts each of those by parsing this module's AST, so
the guarantee fails the build rather than relying on anyone remembering it.

**Credentials are separate on purpose.** This reads ``WEBULL_DATA_APP_KEY`` and
``WEBULL_DATA_APP_SECRET``, never the ``WEBULL_APP_KEY`` the broker trades with.
Production data keys are therefore never in the same variable as the sandbox
trading keys, and the trading adapter cannot pick them up by accident.

**It ships disarmed.** ``from_env`` returns ``None`` unless
``TBOT_WEBULL_QUOTES`` is set on the host, matching ``TBOT_ALLOW_WEBULL`` and
``TBOT_PROTECTIVE_ORDERS_ENABLED``: arming is a host action, never a shipped
default, so a container or a CI run cannot reach a venue nobody asked it to.

**Nothing calls this yet.** It is a source that can be read and measured against
the chain the bot already trusts, before any decision depends on it. Wiring it
into the router is a separate change with its own evidence.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
from dataclasses import dataclass
from typing import Any

from tbot.data.chain import OptionQuote, parse_occ_symbol

__all__ = [
    "ARM_KEY",
    "DEFAULT_DATA_ENDPOINT",
    "MAX_SYMBOLS_PER_REQUEST",
    "WebullQuotes",
    "quote_from_snapshot",
]

log = logging.getLogger(__name__)

ARM_KEY = "TBOT_WEBULL_QUOTES"
"""Host switch. Absent or empty means this source does not exist.

Read from the environment rather than from configuration, and read the same way
`TBOT_ALLOW_WEBULL` is: a value in a settings table is a value a deploy can
carry to a machine that never agreed to it. Arming a venue is a host action.
"""

DEFAULT_DATA_ENDPOINT = "api.sandbox.webull.com"
"""Where quotes are read from unless the host says otherwise.

The SANDBOX by default, deliberately, even though the sandbox declares
`delay_minutes: 15`. The production endpoint is `api.webull.com`, which is also
where real-money orders go, so pointing at it is a decision an operator makes
explicitly through `WEBULL_DATA_ENDPOINT` -- never a default this file chose for
them.
"""

_CATEGORY = "US_OPTION"

MAX_SYMBOLS_PER_REQUEST = 20
"""The venue's hard cap, enforced server-side. Measured 2026-09-18:

    n=1    HTTP 200    140 ms
    n=10   HTTP 200    152 ms
    n=20   HTTP 200    231 ms
    n=25   HTTP 417    ILLEGAL_PARAMETER: "symbols size must be between 1 and 20"

The SDK's own docstring agrees -- "For each request, up to 20 symbols can be
subscribed" -- and the server returns 417 rather than truncating.

**This is the number that decides Webull cannot replace the chain.** The live
chain snapshot holds 2,212 contracts, which is 111 requests per cycle at 25.6
seconds of a 60-second budget, sustained all session, to replace a source that
answers in one request today. This repository has already measured what one slow
source does to the cycle: 8 of 22 cycles took 601 seconds against a 60-second
budget and the dashboard reported the bot as not running.

So this source supplements the contracts under consideration -- one request,
231 ms -- and the full chain stays where it is. `snapshot` chunks rather than
trusting its caller to remember, because a 417 mid-session is a source that
silently stops answering.
"""

CONNECT_TIMEOUT_S = 5.0
READ_TIMEOUT_S = 15.0
"""Every network call has a timeout. Measured: the sandbox answered a one-symbol
snapshot well inside this, and a slow vendor must not consume the cycle budget."""


def _f(row: dict, key: str) -> float | None:
    """A number, or ``None`` when the vendor did not say.

    Never zero. Reading an absent bid size as zero is what made every order
    unfillable the last time this rule was broken, and an absent greek read as
    0.0 is a confident statement that the contract has no exposure.
    """
    raw = row.get(key)
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _when(row: dict, key: str) -> dt.datetime | None:
    """A vendor epoch-millis stamp as an aware UTC datetime, or ``None``.

    Timezone-aware or absent; a naive datetime is an error rather than a
    default-to-UTC, because guessing a zone is how sessions end up an hour wrong.
    """
    raw = row.get(key)
    if raw in (None, "", 0):
        return None
    try:
        return dt.datetime.fromtimestamp(float(raw) / 1000.0, dt.UTC)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


@dataclass(frozen=True, slots=True)
class Snapshot:
    """One contract's quote, with the provenance that travels with it."""

    quote: OptionQuote
    quote_time: dt.datetime | None
    """When the VENUE says this price was true. The thing no free chain gives."""
    delay_minutes: float | None
    """What the venue declares about its own staleness. 15 on the free tier;
    0 is what an OPRA entitlement looks like when it has actually arrived."""

    @property
    def age_s(self) -> float | None:
        """Measured staleness, or ``None`` when the venue did not stamp it.

        `None` rather than an assumed delay: "a 200 response is not health", and
        a freshness gate reading an invented age is worse than one reading a
        dash.
        """
        if self.quote_time is None:
            return None
        return (dt.datetime.now(dt.UTC) - self.quote_time).total_seconds()


def quote_from_snapshot(row: dict) -> Snapshot | None:
    """One snapshot row as an `OptionQuote`, or ``None`` if it cannot be read.

    Returns ``None`` rather than a partially invented quote: a row without a
    symbol, a bid or an ask is not a quote, and filling the gaps would make a
    vendor outage indistinguishable from a wide market.
    """
    symbol = str(row.get("symbol") or "").strip()
    if not symbol:
        return None
    try:
        root, expiry, right, strike = parse_occ_symbol(symbol)
    except Exception:
        log.warning("webull quotes: unreadable OCC symbol %r", symbol)
        return None

    bid, ask = _f(row, "bid"), _f(row, "ask")
    if bid is None or ask is None:
        return None

    volume = _f(row, "volume")
    oi = _f(row, "open_interest")
    vega = _f(row, "vega")
    # `*_known` is how this book distinguishes "the vendor said zero" from "the
    # vendor did not say". Both render as 0.0 in the float; only the flag can
    # tell a downstream reader which it is looking at.
    return Snapshot(
        quote=OptionQuote(
            occ_symbol=symbol, root=root, expiry=expiry, right=right,
            strike=strike, bid=bid, ask=ask,
            # The two fields this whole module exists for.
            bid_size=_f(row, "bid_size"), ask_size=_f(row, "ask_size"),
            last=_f(row, "price") or _f(row, "close") or 0.0,
            volume=volume or 0.0,
            open_interest=oi or 0.0,
            iv=_f(row, "imp_vol") or 0.0,
            delta=_f(row, "delta") or 0.0,
            gamma=_f(row, "gamma") or 0.0,
            theta=_f(row, "theta") or 0.0,
            vega=vega or 0.0,
            volume_known=volume is not None,
            open_interest_known=oi is not None,
            vega_known=vega is not None,
            last_trade_at=_when(row, "last_trade_time"),
        ),
        quote_time=_when(row, "quote_time"),
        delay_minutes=_f(row, "delay_minutes"),
    )


class WebullQuotes:
    """Option quotes from Webull. Reads; cannot trade.

    There is no ``submit``, no ``cancel``, no ``preview`` and no account id on
    this class, and it never imports ``TradeClient``. That is not a convention --
    `tests/test_webull_quotes.py` parses this module and fails the build if any
    of it changes, because the production quotes host and the production
    real-money order host are the same endpoint.
    """

    def __init__(self, *, app_key: str, app_secret: str,
                 endpoint: str = DEFAULT_DATA_ENDPOINT, region: str = "us",
                 connect_timeout_s: float = CONNECT_TIMEOUT_S,
                 read_timeout_s: float = READ_TIMEOUT_S) -> None:
        if not (app_key and app_secret):
            raise ValueError("webull quotes: credentials are incomplete")
        self._app_key = app_key
        self._app_secret = app_secret
        self._endpoint = endpoint
        self._region = region
        self._connect_timeout_s = float(connect_timeout_s)
        self._read_timeout_s = float(read_timeout_s)
        self._api: Any = None

    # ------------------------------------------------------------------ arming
    @classmethod
    def from_env(cls, env: dict | None = None) -> WebullQuotes | None:
        """Build from the host's environment, or ``None`` if it is not armed.

        ``None`` is the shipped answer. A source that constructs itself because
        a key happened to be present is a source nobody chose.
        """
        e = os.environ if env is None else env
        if not str(e.get(ARM_KEY, "")).strip():
            return None
        key = str(e.get("WEBULL_DATA_APP_KEY", "")).strip()
        secret = str(e.get("WEBULL_DATA_APP_SECRET", "")).strip()
        if not (key and secret):
            # Named rather than silently falling back to the TRADING credentials.
            # Those point at the sandbox and belong to the order path; borrowing
            # them here is how a quotes change reaches a venue that takes orders.
            log.warning(
                "%s is set but WEBULL_DATA_APP_KEY/WEBULL_DATA_APP_SECRET are "
                "not; refusing to borrow the trading credentials", ARM_KEY)
            return None
        return cls(
            app_key=key, app_secret=secret,
            endpoint=(str(e.get("WEBULL_DATA_ENDPOINT", "")).strip()
                      or DEFAULT_DATA_ENDPOINT),
            region=(str(e.get("WEBULL_DATA_REGION", "")).strip() or "us"),
        )

    # ------------------------------------------------------------------ client
    def _client(self) -> Any:
        """The SDK's option market-data operations, built once.

        ``DataClient`` only. The trading client is not imported in this module
        and must not be: on production both are reached through the same
        endpoint, so the only thing separating a quote from a real-money order
        is which class is constructed.
        """
        if self._api is not None:
            return self._api
        try:
            from webull.core.client import ApiClient
            from webull.data.data_client import DataClient
        except ImportError as exc:                     # pragma: no cover - env
            raise RuntimeError(
                "webull quotes: the SDK is not installed. It is an optional "
                "extra so a host that has not asked for the venue cannot reach "
                "it. `pip install '.[webull]'` to add it."
            ) from exc
        client = ApiClient(self._app_key, self._app_secret, self._region,
                           connect_timeout=self._connect_timeout_s,
                           timeout=self._read_timeout_s)
        client.add_endpoint(self._region, self._endpoint)
        self._api = DataClient(client).option_market_data
        return self._api

    # ------------------------------------------------------------------- reads
    def snapshot(self, symbols: list[str]) -> dict[str, Snapshot]:
        """Quotes for these OCC symbols, keyed by symbol.

        Never raises: a source that can fail the cycle is a new way to stop
        trading. An unreachable vendor returns ``{}`` and says so in the log,
        which is what a degraded mode looks like.

        Symbols the vendor did not answer for are simply absent from the result
        rather than present and empty, so a caller cannot mistake silence for a
        market with no bid.
        """
        if not symbols:
            return {}
        wanted = list(symbols)
        out: dict[str, Snapshot] = {}
        # Chunked here rather than in the caller. The cap is the venue's and it
        # is enforced with a 417, so a caller that forgets does not get a short
        # answer -- it gets a source that stopped working, mid-session, with a
        # message about a parameter.
        for i in range(0, len(wanted), MAX_SYMBOLS_PER_REQUEST):
            batch = wanted[i:i + MAX_SYMBOLS_PER_REQUEST]
            try:
                resp = self._client().get_option_snapshot(batch, _CATEGORY)
            except Exception as exc:
                log.warning("webull quotes: snapshot failed for %d symbol(s) "
                            "(%s)", len(batch), type(exc).__name__)
                continue
            try:
                body = resp.json() if hasattr(resp, "json") else resp
            except Exception:
                log.warning("webull quotes: snapshot body was not readable JSON")
                continue
            if not isinstance(body, list):
                log.warning("webull quotes: snapshot returned %s, not a list",
                            type(body).__name__)
                continue
            for row in body:
                if not isinstance(row, dict):
                    continue
                snap = quote_from_snapshot(row)
                if snap is not None:
                    out[snap.quote.occ_symbol] = snap
        return out
