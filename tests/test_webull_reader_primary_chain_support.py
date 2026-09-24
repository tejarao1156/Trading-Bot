"""The reader methods the primary-chain builder needs (G1 in
``docs/audit/DESIGN-webull-primary-chain.md`` §6), and nothing about the
existing quotes overlay.

Every test here is named after the mistake it guards, same as
``test_webull_quotes.py``, which stays untouched: this file only adds.
"""
import datetime as dt

import pytest

from tbot.data.webull_quotes import (
    ARM_KEY,
    BREAKER_COOLDOWN_S,
    BREAKER_THRESHOLD,
    TBOT_WEBULL_CHAIN,
    WebullQuotes,
    armed_for,
)


class _Resp:
    """A stand-in for the SDK's ``requests.Response``: only ``.json()`` matters
    to this reader, exactly like the fixture already used for ``snapshot``."""

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


# ------------------------------------------------------------ the 429 breaker
def test_a_rate_limited_venue_was_asked_again_in_the_same_cycle():
    """HTTP 429 must open the breaker at once, not after `BREAKER_THRESHOLD`
    consecutive failures.

    Without the fix, three symbols chunked into three 20-symbol requests
    would all go out in the same `snapshot()` call before the old
    threshold-of-3 rule ever tripped -- asking a venue that had just told us
    to stop, twice more, in the same cycle, is the mistake this guards.
    """
    class _RateLimited(Exception):
        # The real `webull.core.exception.exceptions.ServerException` carries
        # exactly this attribute (`http_status`); a local fake is used rather
        # than importing the optional SDK, matching how every other fake venue
        # in `test_webull_quotes.py` is a plain duck-typed class.
        http_status = 429

    class RateLimitedVenue:
        def __init__(self):
            self.calls = 0

        def get_option_snapshot(self, symbols, category):
            self.calls += 1
            raise _RateLimited("too many requests")

    q = WebullQuotes(app_key="k", app_secret="s")
    fake = RateLimitedVenue()
    q._api = fake
    # 60 symbols chunks into 3 requests of 20 (MAX_SYMBOLS_PER_REQUEST).
    symbols = [f"TSLA26092{i % 9}C0037000{i % 9}" for i in range(60)]
    out = q.snapshot(symbols)

    assert out == {}
    assert fake.calls == 1, (
        f"the venue was asked {fake.calls} time(s) after one HTTP 429 -- a "
        f"rate limit must open the breaker immediately, not wait for "
        f"BREAKER_THRESHOLD ({BREAKER_THRESHOLD}) consecutive failures")
    assert q._breaker_open() is True
    assert q.breaker_reason() is not None
    assert "breaker open" in q.breaker_reason()


def test_an_ordinary_failure_still_waits_for_the_threshold():
    """The 429 fast-path must not swallow the ordinary rule: ordinary errors
    (timeouts, DNS, a 500) still need `BREAKER_THRESHOLD` in a row, so one
    blip on a working venue costs one cycle's supplement and nothing more."""
    class Flaky:
        def __init__(self):
            self.calls = 0

        def get_option_snapshot(self, symbols, category):
            self.calls += 1
            raise RuntimeError("timeout")

    q = WebullQuotes(app_key="k", app_secret="s")
    fake = Flaky()
    q._api = fake
    symbols = [f"TSLA26092{i % 9}C0037000{i % 9}" for i in range(60)]
    q.snapshot(symbols)

    assert fake.calls == 3, "an ordinary failure must not open the breaker early"
    assert q._breaker_open() is True


# ------------------------------------------------------ the SDK retry policy
def test_the_sdk_retry_policy_would_sleep_inside_the_cycle(monkeypatch):
    """`auto_retry` must be pinned `False` on the constructor call itself,
    never left to whatever the SDK currently defaults to.

    F8: with retries on, `_handle_retry_and_timeout`
    (`webull/core/client.py:315-316`) calls `time.sleep` on the thread that
    owns the cycle budget -- the exact failure the crawl-delay rule
    (CLAUDE.md) was written for, arriving through a different door.
    """
    calls = {}

    class FakeApiClient:
        def __init__(self, app_key, app_secret, region, **kwargs):
            calls["kwargs"] = kwargs

        def add_endpoint(self, region, endpoint):
            pass

    class FakeOptionOps:
        def get_option_snapshot(self, symbols, category):
            return []

    class FakeDataClient:
        def __init__(self, api_client):
            self.option_market_data = FakeOptionOps()
            self.instrument = object()
            self.market_data = object()

    monkeypatch.setattr("webull.core.client.ApiClient", FakeApiClient)
    monkeypatch.setattr("webull.data.data_client.DataClient", FakeDataClient)

    q = WebullQuotes(app_key="k", app_secret="s")
    q.snapshot(["TSLA260921C00370000"])   # forces `_build_data_client()` to run

    assert "kwargs" in calls, "the fake ApiClient was never constructed"
    assert calls["kwargs"].get("auto_retry") is False, (
        f"ApiClient was built with auto_retry={calls['kwargs'].get('auto_retry')!r} "
        "-- a retry policy that sleeps inside the cycle must never be left to "
        "the SDK's own default")


# --------------------------------------------------------------- the listing
def _listing_row(*, expiry: str, near: bool) -> dict:
    """A row shaped like `option_listing_v2`'s documented field set
    (`docs/audit/webull-data-capabilities.md`). This reader does not
    interpret these fields -- that is the chain builder's job (G2) -- so the
    exact values only need to be internally consistent, not exhaustive."""
    return {
        "instrument_id": f"{expiry}-{'N' if near else 'F'}",
        "root_symbol": "TSLA",
        "def_type": "STANDARD",
        "multiplier": 100,
        "status": "LISTING",
        "expiration_date": expiry,
        "option_type": "CALL",
        "strike_price": "400.00",
    }


class _FakeInstrument:
    """Two pages, keyed by the `pagination_key` the caller sends back in."""

    def __init__(self, pages: dict):
        self._pages = pages
        self.calls: list[dict] = []

    def list_option_contracts(self, **kwargs):
        self.calls.append(kwargs)
        return self._pages[kwargs.get("pagination_key")]


def test_the_listing_page_key_was_dropped_so_near_expiries_were_never_listed():
    """F7: the captured page 1 held 1,000 rows and only 5 far expiries; the
    near ones are on page 2, reachable only if the key naming it survives
    the round trip from the body, through the caller, back into the request.

    If `pagination_key` is read incorrectly (or not threaded back into the
    next `list_option_contracts` call), page 2 is never reached and every
    near-dated TSLA contract -- the ones the trade band actually needs --
    silently does not exist for this reader's caller.
    """
    far_expiries = ["2026-12-18", "2027-03-19", "2027-06-18",
                     "2027-09-17", "2028-01-21"]
    page1_rows = [_listing_row(expiry=far_expiries[i % 5], near=False)
                  for i in range(1000)]
    page2_rows = [_listing_row(expiry="2026-09-26", near=True),
                  _listing_row(expiry="2026-10-03", near=True)]

    fake = _FakeInstrument({
        None: _Resp({"instruments": page1_rows, "pagination_key": "PAGE2KEY"}),
        "PAGE2KEY": _Resp({"instruments": page2_rows}),
    })
    q = WebullQuotes(app_key="k", app_secret="s")
    q._instrument_api = fake

    page1 = q.list_contracts("TSLA", None)
    assert page1 is not None
    rows1, key1 = page1
    assert len(rows1) == 1000
    assert key1 == "PAGE2KEY", (
        "the pagination key was dropped -- page 2's near expiries are now "
        "unreachable, exactly as F7 measured live")

    page2 = q.list_contracts("TSLA", key1)
    assert page2 is not None
    rows2, key2 = page2
    assert [r["instrument_id"] for r in rows2] == \
        [r["instrument_id"] for r in page2_rows]
    assert key2 is None, "the last page must not manufacture a further key"

    assert fake.calls[1]["pagination_key"] == "PAGE2KEY", (
        "the key was read off page 1 but not threaded back into the request "
        "for page 2")
    assert fake.calls[0]["underlying_symbols"] == "TSLA"
    assert fake.calls[0]["status"] == "LISTING"


def test_a_listing_request_that_raises_returns_none_not_an_empty_page():
    """`None` (unreadable) must never collapse into `([], None)` (last page):
    the two mean opposite things to a caller paging until the key runs out."""
    class Boom:
        def list_option_contracts(self, **kwargs):
            raise RuntimeError("vendor down")

    q = WebullQuotes(app_key="k", app_secret="s")
    q._instrument_api = Boom()
    assert q.list_contracts("TSLA", None) is None


def test_the_listing_breaker_skips_the_request_entirely_once_open():
    """`list_contracts` must return at once with no request while the
    breaker is open -- it must never dial the venue at all.

    A call that *raises* to prove "never asked" is not a safe witness here:
    `list_contracts`'s own `except Exception` (immediately below the guard
    this test protects) catches any exception the client raises and turns
    it into the same `None` this test asserts for the correct case, so a
    breaker-open bug that lets the call through would raise, get swallowed,
    and still return `None` -- passing a raise-based version of this test
    even with the guard deleted. Record whether the venue was dialled
    instead, and assert on that record directly, so removing the
    `if self._breaker_open(): return None` guard in `list_contracts` makes
    this test fail rather than pass."""
    class Spy:
        def __init__(self):
            self.calls: list[dict] = []

        def list_option_contracts(self, **kwargs):
            self.calls.append(kwargs)
            return _Resp({"instruments": []})

    spy = Spy()
    q = WebullQuotes(app_key="k", app_secret="s")
    q._instrument_api = spy
    q._failures = BREAKER_THRESHOLD
    q._open_until = q._clock() + BREAKER_COOLDOWN_S
    assert q.list_contracts("TSLA", None) is None
    assert spy.calls == [], (
        "the venue was dialled while the breaker was open: "
        f"{spy.calls!r}")


# ---------------------------------------------------------- the stock print
def test_the_stock_print_was_stamped_naive_or_read_as_zero():
    """`quote_time` must become an aware UTC datetime, and an absent (or
    zero-epoch) stamp must become `None` -- never a naive datetime and never
    a silent "1970" standing in for "the venue did not say"."""
    stamped_row = {"symbol": "TSLA", "price": "382.92", "bid": "382.90",
                   "ask": "382.94", "quote_time": 1789761599000}

    class StampedMarket:
        def get_snapshot(self, symbols, category, **kw):
            return _Resp([stamped_row])

    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = StampedMarket()
    snap = q.stock_snapshot("TSLA")
    assert snap is not None
    assert snap.price == pytest.approx(382.92)
    assert (snap.bid, snap.ask) == (pytest.approx(382.90), pytest.approx(382.94))
    assert snap.quote_time is not None
    assert snap.quote_time.tzinfo is not None, "a naive stamp belongs to no zone"
    assert snap.quote_time == dt.datetime.fromtimestamp(
        1789761599000 / 1000.0, dt.UTC)

    class _OneRowMarket:
        def __init__(self, row):
            self._row = row

        def get_snapshot(self, symbols, category, **kw):
            return _Resp([self._row])

    for absent_value in (None, "", 0):
        row = dict(stamped_row)
        row["quote_time"] = absent_value

        q2 = WebullQuotes(app_key="k", app_secret="s")
        q2._market_api = _OneRowMarket(row)
        snap2 = q2.stock_snapshot("TSLA")
        assert snap2 is not None
        assert snap2.quote_time is None, (
            f"quote_time={absent_value!r} became {snap2.quote_time!r} -- an "
            "absent stamp must never become a zero epoch")


def test_a_stock_snapshot_with_no_readable_price_is_refused_not_zeroed():
    row = {"symbol": "TSLA", "bid": "382.90", "ask": "382.94"}

    class NoPriceMarket:
        def get_snapshot(self, symbols, category, **kw):
            return _Resp([row])

    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = NoPriceMarket()
    assert q.stock_snapshot("TSLA") is None


def test_a_stock_snapshot_failure_returns_none_and_never_raises():
    class Boom:
        def get_snapshot(self, symbols, category, **kw):
            raise RuntimeError("vendor down")

    q = WebullQuotes(app_key="k", app_secret="s")
    q._market_api = Boom()
    assert q.stock_snapshot("TSLA") is None


# --------------------------------------------------------- the chain switch
def test_arming_the_chain_armed_the_overlay_too():
    """`armed_for` keeps the two switches separate; `from_env({})` is `None`;
    and setting *only* `TBOT_WEBULL_CHAIN` still builds the one shared reader
    (design §5: one instance, one per-host breaker, for both features)."""
    assert armed_for({}) == frozenset()
    assert armed_for({ARM_KEY: "1"}) == frozenset({"quotes"})
    assert armed_for({TBOT_WEBULL_CHAIN: "1"}) == frozenset({"chain"})
    assert armed_for({ARM_KEY: "1", TBOT_WEBULL_CHAIN: "1"}) == \
        frozenset({"quotes", "chain"})
    assert armed_for({ARM_KEY: "", TBOT_WEBULL_CHAIN: "   "}) == frozenset()

    assert WebullQuotes.from_env({}) is None

    chain_only = WebullQuotes.from_env({
        TBOT_WEBULL_CHAIN: "1", "WEBULL_DATA_APP_KEY": "k",
        "WEBULL_DATA_APP_SECRET": "s"})
    assert isinstance(chain_only, WebullQuotes), (
        "arming only the chain switch must still build the one shared reader "
        "that the overlay uses too")

    # Missing data credentials must be refused the same way regardless of
    # which switch asked for the reader.
    assert WebullQuotes.from_env({TBOT_WEBULL_CHAIN: "1"}) is None
