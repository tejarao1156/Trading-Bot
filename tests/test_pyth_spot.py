"""Pyth as the corroborating real-time spot, and the reason for every rule.

``freshmark`` will not correct a stale option mark unless a *second* real-time
source agrees with the one it corrects towards. Until now that second source was
``api.nasdaq.com``, which publishes a blanket ``User-agent: * / Disallow: /``.
This is the permitted replacement.

**Measured live 2026-09-14, 06:07-06:12 UTC (02:07 ET), against the endpoint
itself** -- not recalled, and not taken from a document:

* ``GET https://hermes.pyth.network/v2/updates/price/latest?ids[]=<id>``
  without an ``Authorization`` header returns **401 unauthorized**; with
  ``Bearer <key>`` it returns 200.
* ``/v2/price_feeds?query=TSLA&asset_type=equity`` resolves
  ``Equity.US.TSLA/USD`` -- "TESLA INC / US DOLLAR", ``nasdaq_symbol`` TSLA --
  to feed id ``16dad506...0632f1``, the id pinned in the module. The **same**
  query also returns ``Equity.Index.TSLA/USD``, "PYTH PRICE IN USD FOR TSLA
  24/7", which is a different instrument and must never be picked up by a
  loose match.
* One reading, byte for byte::

      {"conf": "3000", "expo": -5, "price": "36049500",
       "publish_time": 1789366038}

  = $360.4950 with a band of $0.0300, stamped 2026-09-14T06:07:18+00:00.
* 12 further polls a second apart: **12 distinct publish_times of 12**, age
  p50 0.56s / max 1.09s, request latency p50 53ms / max 200ms, confidence
  $0.0900 flat (2.50 bp).
* ``https://hermes.pyth.network/robots.txt`` -> **404**, no robots.txt at all;
  ``https://pyth.network/robots.txt`` -> ``User-agent: * / Allow: /``. Checked
  before the source was added, which is the standing rule.

**It ticks overnight, and that is a trap as well as a feature.** Those twelve
polls were taken at 02:07 ET with the market shut. Every one carried a fresh
``publish_time`` and *the same price*, 360.5800, to four decimal places. So a
fresh stamp from this feed is not evidence of a trade, the clock cannot be the
guide, and nothing here treats it as one: the confidence band decides whether a
reading votes, and ``freshmark._window_reason`` -- not this module -- is what
refuses to correct a frozen option book outside the session.
"""

from __future__ import annotations

import datetime as dt
import logging

import httpx
import pytest
import respx

from tbot.compute.freshmark import MAX_SPOT_DISAGREEMENT
from tbot.data.spot import (
    MAX_PYTH_CONF,
    MAX_PYTH_STAMP_AGE_S,
    PYTH_BREAKER_COOLDOWN_S,
    PYTH_BREAKER_FAILURES,
    PYTH_FEEDS_URL,
    PYTH_HERMES_URL,
    PYTH_SYMBOL,
    PYTH_TSLA_FEED_ID,
    PythQuote,
    PythSpotClient,
    RotatingSpot,
    nasdaq_allowed,
    parse_pyth,
    pyth_key,
    pyth_source,
)

# The exact instant of the reading quoted in the docstring above.
STAMP = 1789366038
NOW = dt.datetime(2026, 9, 14, 6, 7, 18, tzinfo=dt.UTC)

KEY = "k" * 44          # the real key is 44 characters; its value is never used


def _payload(price="36049500", conf="3000", expo=-5, publish_time=STAMP,
             feed_id=PYTH_TSLA_FEED_ID):
    """The live shape, exactly as the endpoint returned it."""
    return {
        "binary": {"encoding": "hex", "data": ["504e4155"]},
        "parsed": [{
            "id": feed_id,
            "price": {"price": price, "conf": conf, "expo": expo,
                      "publish_time": publish_time},
            "ema_price": {"price": "36049623", "conf": "391", "expo": expo,
                          "publish_time": publish_time},
            "metadata": {"prev_publish_time": publish_time - 1,
                         "proof_available_time": publish_time,
                         "slot": 35787320760},
        }],
    }


def _feeds_payload():
    """Both TSLA feeds, as `/v2/price_feeds?query=TSLA` really returns them."""
    return [
        {"id": PYTH_TSLA_FEED_ID,
         "attributes": {"asset_type": "Equity",
                        "description": "TESLA INC / US DOLLAR",
                        "display_symbol": "TSLA", "nasdaq_symbol": "TSLA",
                        "quote_currency": "USD", "symbol": "Equity.US.TSLA/USD",
                        "min_channel": "fixed_rate@50ms"}},
        {"id": "e6da44bff5b8b06897a3739dd331b440d6662595bb862e37046892c568ae3fc0",
         "attributes": {"asset_type": "Equity",
                        "description": "PYTH PRICE IN USD FOR TSLA 24/7",
                        "display_symbol": "PYTH TSLA", "quote_currency": "USD",
                        "symbol": "Equity.Index.TSLA/USD",
                        "min_channel": "fixed_rate@50ms"}},
    ]


def _routes(price_response=None, feeds_response=None):
    """Register both endpoints. Returns the price route so calls can be counted."""
    respx.get(url__startswith=PYTH_FEEDS_URL).mock(
        return_value=feeds_response or httpx.Response(200, json=_feeds_payload()))
    return respx.get(url__startswith=PYTH_HERMES_URL).mock(
        return_value=price_response or httpx.Response(200, json=_payload()))


def _client(**kw):
    kw.setdefault("key", KEY)
    return PythSpotClient(**kw)


# ------------------------------------------------------------------ parsing
def test_the_price_is_the_mantissa_scaled_by_its_own_exponent():
    """``price`` is an integer string and ``expo`` is where the point goes.

    Reading the mantissa as dollars would have made TSLA $36,049,500. Both the
    price and the confidence carry the same exponent, and both are scaled.
    """
    q = parse_pyth(_payload(), feed_id=PYTH_TSLA_FEED_ID)
    assert q is not None
    assert q.price == pytest.approx(360.4950)
    assert q.conf == pytest.approx(0.0300)
    assert q.at == NOW, "publish_time is Unix seconds, and the stamp is aware"
    assert q.at.tzinfo is not None, "a naive datetime is an error, not a default"
    assert q.feed_id == PYTH_TSLA_FEED_ID, "provenance travels with the number"


def test_the_confidence_band_is_kept_rather_than_thrown_away():
    """Pyth publishes its own error bars, and a widening band is the signal.

    Keeping only the point estimate is exactly "unknown is not zero" in
    reverse: it reports a number as certain because the uncertainty was
    discarded before anyone looked at it.
    """
    q = parse_pyth(_payload(conf="11500"), feed_id=PYTH_TSLA_FEED_ID)
    assert q.conf == pytest.approx(0.115)
    # The band is printed to four decimals: rounded to cents a $0.0049 band and
    # a $0.0000 one look identical, and the whole point is the difference.
    assert "0.1150" in q.describe() and "360.50" in q.describe()


@pytest.mark.parametrize("conf", ["0", "-100", None, "", "nonsense"])
def test_a_missing_confidence_is_refused_rather_than_read_as_certainty(conf):
    """A band of zero is not a measurement of certainty; it is an absent one.

    Observed in 13 live readings: never zero, never absent. If it ever is, the
    conservative branch is to drop the reading, because the *whole* reason to
    take this source is that it states its own error.
    """
    assert parse_pyth(_payload(conf=conf), feed_id=PYTH_TSLA_FEED_ID) is None


@pytest.mark.parametrize("price", ["0", "-36049500", None, "", "nonsense"])
def test_an_unusable_price_never_becomes_a_reading(price):
    """A zero spot reaching the correction turns a $5.00 mid into $190.00."""
    assert parse_pyth(_payload(price=price), feed_id=PYTH_TSLA_FEED_ID) is None


@pytest.mark.parametrize("payload", [None, {}, {"parsed": []},
                                     {"parsed": [{"id": PYTH_TSLA_FEED_ID}]},
                                     {"parsed": "not a list"}])
def test_an_unreadable_payload_is_absent_rather_than_an_exception(payload):
    """A cycle never raises, and a parse failure is never a number."""
    assert parse_pyth(payload, feed_id=PYTH_TSLA_FEED_ID) is None


def test_a_payload_for_another_feed_is_never_read_as_tsla():
    """Never mix sources inside one snapshot -- or instruments, either.

    The response echoes the feed id it answered for. If that is not the id that
    was asked for, the price belongs to something else and reading it as TSLA
    would price the book against a different instrument entirely.
    """
    other = "e6da44bff5b8b06897a3739dd331b440d6662595bb862e37046892c568ae3fc0"
    assert parse_pyth(_payload(feed_id=other), feed_id=PYTH_TSLA_FEED_ID) is None
    # A 0x prefix and upper case are the same id, not a different one.
    q = parse_pyth(_payload(feed_id="0x" + PYTH_TSLA_FEED_ID.upper()),
                   feed_id=PYTH_TSLA_FEED_ID)
    assert q is not None and q.price == pytest.approx(360.4950)


# ------------------------------------------------------- the confidence gate
def test_the_gate_is_half_the_measured_correction_break_even():
    """Not a number chosen by taste.

    ``freshmark`` measured $0.75 of spot error as the point where correcting a
    mark becomes worse than leaving it stale. Two sources corroborate each
    other, so a single source whose *own* published band already eats half that
    budget cannot be the one that certifies the other. Tonight's readings --
    $0.03 to $0.115 -- sit three to twelve times inside it, so the gate does
    not quietly exclude a normal tick.
    """
    assert pytest.approx(MAX_SPOT_DISAGREEMENT / 2.0) == MAX_PYTH_CONF
    assert pytest.approx(0.375) == MAX_PYTH_CONF


@respx.mock
def test_a_band_wider_than_the_gate_does_not_vote():
    """The honest response to a widening band is to stop voting on the tick."""
    _routes(price_response=httpx.Response(200, json=_payload(conf="40000")))
    assert _client().fetch(now=NOW) is None, "$0.40 is past the $0.375 gate"


@respx.mock
def test_a_band_inside_the_gate_still_votes():
    _routes(price_response=httpx.Response(200, json=_payload(conf="30000")))
    q = _client().fetch(now=NOW)
    assert q is not None and q.conf == pytest.approx(0.30)


@respx.mock
def test_the_gate_refuses_rather_than_widening_the_price():
    """A wide band is not a wide price; it is a reading that does not vote.

    Turning the band into a price range and voting the edge of it would be
    inventing a print nobody made.
    """
    # Stamped now, so the *only* thing that can refuse this reading is its band.
    # `RotatingSpot.poll` asks a source with no arguments, so the client reads
    # the real clock here rather than a frozen one.
    now = dt.datetime.now(dt.UTC)
    _routes(price_response=httpx.Response(
        200, json=_payload(conf="50000", publish_time=int(now.timestamp()))))
    r = RotatingSpot(sources=[("pyth", _client())])
    assert r.poll(now) is None
    assert r.consensus(now) is None, "no reading at all, not a widened one"


# ------------------------------------------------------------ the vendor clock
@respx.mock
def test_a_publish_time_that_stopped_moving_is_refused():
    """Measured age p50 0.56s, max 1.09s over 12 polls.

    A stamp minutes old from a feed that republishes every 50ms means the feed
    is stuck, not that the market is quiet. The bound is ~27x the worst age
    actually observed, so it fires only when something is genuinely wrong.
    """
    _routes()
    late = NOW + dt.timedelta(seconds=MAX_PYTH_STAMP_AGE_S + 1)
    assert _client().fetch(now=late) is None
    ok = NOW + dt.timedelta(seconds=MAX_PYTH_STAMP_AGE_S - 1)
    assert _client().fetch(now=ok) is not None


@respx.mock
def test_a_stamp_from_the_future_is_refused_rather_than_treated_as_fresh():
    """A clock that disagrees by minutes is a clock nobody may price against."""
    _routes()
    early = NOW - dt.timedelta(seconds=MAX_PYTH_STAMP_AGE_S + 1)
    assert _client().fetch(now=early) is None


@respx.mock
def test_it_ticks_outside_the_session_and_the_band_decides_not_the_clock():
    """Measured at 02:07 ET: 12 fresh stamps, one unchanging price.

    This module does not gate on the session, deliberately. The stamp is
    genuinely fresh overnight and the band is genuinely narrow, so there is
    nothing here to refuse -- what a fresh stamp does *not* prove is that a
    trade happened. The refusal that matters lives in
    ``freshmark._window_reason``, which will not correct a frozen option book
    outside the session whatever the spot says.
    """
    _routes()
    overnight = dt.datetime(2026, 9, 14, 6, 7, 19, tzinfo=dt.UTC)   # 02:07 ET
    q = _client().fetch(now=overnight)
    assert q is not None, "the feed does tick overnight and the reading is real"
    assert q.conf <= MAX_PYTH_CONF


# ------------------------------------------------- resolving the feed by symbol
@respx.mock
def test_the_24_7_index_feed_is_never_mistaken_for_the_us_equity_feed():
    """``query=TSLA`` returns two instruments and only one is the stock.

    ``Equity.Index.TSLA/USD`` -- "PYTH PRICE IN USD FOR TSLA 24/7" -- is a
    different product with a different price. A substring match on "TSLA"
    would take whichever came first.
    """
    route = _routes()
    c = _client(feed_id="stale-placeholder")
    assert c.fetch(now=NOW) is not None
    assert c.feed_id == PYTH_TSLA_FEED_ID
    asked = str(route.calls[0].request.url)
    assert PYTH_TSLA_FEED_ID in asked
    assert "e6da44bf" not in asked


@respx.mock
def test_resolution_failure_keeps_the_pinned_id_rather_than_stopping():
    """The id was verified against the live endpoint, so it is a safe fallback.

    A source that cannot be re-resolved is not a source that is wrong.
    """
    route = _routes(feeds_response=httpx.Response(503))
    c = _client()
    q = c.fetch(now=NOW)
    assert q is not None and c.feed_id == PYTH_TSLA_FEED_ID
    assert PYTH_TSLA_FEED_ID in str(route.calls[0].request.url)


@respx.mock
def test_the_symbol_is_resolved_once_per_process_not_once_per_cycle():
    """Rotation exists so hosts are asked rarely; a lookup per cycle undoes it."""
    feeds = respx.get(url__startswith=PYTH_FEEDS_URL).mock(
        return_value=httpx.Response(200, json=_feeds_payload()))
    respx.get(url__startswith=PYTH_HERMES_URL).mock(
        return_value=httpx.Response(200, json=_payload()))
    c = _client()
    for _ in range(3):
        assert c.fetch(now=NOW) is not None
    assert feeds.call_count == 1


@respx.mock
def test_a_symbol_with_no_match_keeps_the_pinned_id():
    _routes(feeds_response=httpx.Response(200, json=[]))
    c = _client()
    assert c.fetch(now=NOW) is not None
    assert c.feed_id == PYTH_TSLA_FEED_ID


# --------------------------------------------------------------- the network
@respx.mock
def test_the_bearer_token_is_sent_because_the_endpoint_returns_401_without_it():
    """Measured: no header -> HTTP 401 unauthorized. With it -> 200."""
    route = _routes()
    assert _client().fetch(now=NOW) is not None
    assert route.calls[0].request.headers["Authorization"] == f"Bearer {KEY}"


@respx.mock
@pytest.mark.parametrize("response", [httpx.Response(401), httpx.Response(429),
                                      httpx.Response(500),
                                      httpx.Response(200, text="not json")])
def test_a_failing_source_is_absent_rather_than_an_exception(response):
    """A failing source drops out of the vote. It never takes the cycle down."""
    _routes(price_response=response)
    assert _client().fetch(now=NOW) is None


@respx.mock
def test_a_network_error_is_absent_rather_than_an_exception():
    respx.get(url__startswith=PYTH_FEEDS_URL).mock(
        side_effect=httpx.ConnectError("down"))
    respx.get(url__startswith=PYTH_HERMES_URL).mock(
        side_effect=httpx.ReadTimeout("slow"))
    assert _client().fetch(now=NOW) is None


def test_every_call_carries_a_timeout():
    """One slow host cannot consume the cycle budget.

    Five seconds against a measured p50 of 53ms and a max of 200ms -- 25x the
    worst observed, and a third of the 15s ingest budget.
    """
    c = _client()
    assert c.timeout_s == 5.0
    assert c._http().timeout.read == pytest.approx(5.0)
    assert c._http().timeout.connect == pytest.approx(5.0)
    c.close()


@respx.mock
def test_a_host_that_keeps_failing_is_skipped_for_a_cooldown():
    """The per-host breaker, in the smallest form this source needs.

    Every network call has a timeout *and* a breaker. Rotation already keeps
    the request rate low; this keeps a dead host from spending the cycle's
    budget on a guaranteed failure, and keeps the bot from hammering a host
    that is telling it to stop.
    """
    route = _routes(price_response=httpx.Response(500))
    c = _client()
    for _ in range(PYTH_BREAKER_FAILURES):
        assert c.fetch(now=NOW) is None
    n = route.call_count
    assert c.fetch(now=NOW + dt.timedelta(seconds=1)) is None
    assert route.call_count == n, "the breaker is open; nothing was asked"

    route.mock(return_value=httpx.Response(200, json=_payload()))
    later = NOW + dt.timedelta(seconds=PYTH_BREAKER_COOLDOWN_S + 1)
    assert c.fetch(now=later) is None, "the stamp is now stale, but it did ask"
    assert route.call_count == n + 1, "the cooldown elapsed, so it asked again"


@respx.mock
def test_a_success_closes_the_breaker_again():
    route = _routes(price_response=httpx.Response(500))
    c = _client()
    for _ in range(PYTH_BREAKER_FAILURES - 1):
        assert c.fetch(now=NOW) is None
    route.mock(return_value=httpx.Response(200, json=_payload()))
    assert c.fetch(now=NOW) is not None
    route.mock(return_value=httpx.Response(500))
    for _ in range(PYTH_BREAKER_FAILURES):
        assert c.fetch(now=NOW) is None
    n = route.call_count
    assert c.fetch(now=NOW) is None
    assert route.call_count == n, "the count restarted after the success"


# ------------------------------------------------------------------ the key
def test_the_key_is_read_from_either_name_and_absence_is_not_a_crash():
    assert pyth_key({"PYTH": KEY}) == KEY
    assert pyth_key({"PYTH_API_KEY": KEY}) == KEY
    assert pyth_key({"PYTH": "  " + KEY + " "}) == KEY, "a pasted key has spaces"
    assert pyth_key({}) is None
    assert pyth_key({"PYTH": ""}) is None
    assert pyth_key({"PYTH": "   "}) is None


def test_no_key_configured_is_a_missing_source_not_a_broken_one():
    """The bot runs without Pyth; it simply has one fewer opinion.

    No single point of failure: an unkeyed deployment loses corroboration and
    therefore the correction, which is the documented degraded mode, not a
    crash and not an uncorroborated correction taken anyway.
    """
    assert pyth_source({}) is None
    src = pyth_source({"PYTH": KEY})
    assert src is not None
    name, client = src
    assert name == "pyth" and isinstance(client, PythSpotClient)
    client.close()


@respx.mock
def test_the_api_key_never_reaches_a_log_line(caplog):
    """Every prompt is public and so is every log file.

    The key is a bearer credential: it goes in a header, and nothing that can
    be written to disk may carry it.
    """
    _routes(price_response=httpx.Response(401, text="unauthorized"))
    with caplog.at_level(logging.DEBUG):
        assert _client().fetch(now=NOW) is None
    assert KEY not in caplog.text
    assert "Bearer" not in caplog.text


def test_the_client_repr_never_carries_the_key():
    """A dataclass prints every field it has.

    This object lives in `RotatingSpot.sources`, so it appears in that
    object's repr too -- which is what a pytest failure line, a debugger and
    any `log.info("%s", client)` will print. Found by reading a test failure
    that printed the (fake) key in full.
    """
    c = _client()
    assert KEY not in repr(c)
    assert KEY not in repr(RotatingSpot(sources=[("pyth", c)]))
    assert c.key == KEY, "hidden from the repr, not from the code"


@respx.mock
def test_the_key_is_not_in_the_url_where_a_proxy_log_would_keep_it():
    route = _routes()
    _client().fetch(now=NOW)
    assert KEY not in str(route.calls[0].request.url)


# ----------------------------------------------------------- into the vote
@respx.mock
def test_the_reading_joins_the_rotation_carrying_its_band():
    """The rotation records the price *and* the band, not the price alone."""
    now = dt.datetime.now(dt.UTC)
    _routes(price_response=httpx.Response(
        200, json=_payload(publish_time=int(now.timestamp()))))
    r = RotatingSpot(sources=[("pyth", _client())])
    reading = r.poll(now)
    assert reading is not None
    assert reading.source == "pyth"
    assert reading.price == pytest.approx(360.4950)
    assert reading.conf == pytest.approx(0.03)
    assert "0.03" in r.describe(now)


@respx.mock
def test_pyth_alone_is_uncorroborated_rather_than_agreeing_with_itself():
    """One source is one opinion, however fresh it is.

    ``freshmark`` refuses to correct on an uncorroborated spot, so reporting
    0.0 disagreement for a single source would switch the correction on with
    no second opinion behind it. Adding Pyth does not change that rule; it
    provides the second opinion that satisfies it.
    """
    now = dt.datetime.now(dt.UTC)
    _routes(price_response=httpx.Response(
        200, json=_payload(publish_time=int(now.timestamp()))))
    r = RotatingSpot(sources=[("pyth", _client())])
    assert r.poll(now) is not None
    assert r.disagreement(now) is None
    assert "uncorroborated" in r.describe(now)
    # Against an independently obtained price there *is* a measurement.
    assert r.gap_against(360.70, now) == pytest.approx(0.205, abs=1e-6)


def test_pyths_arrival_does_not_silently_enable_the_disallowed_host():
    """The whole point of adding Pyth is to stop needing `api.nasdaq.com`.

    A permitted source arriving must not quietly flip the gate on the
    prohibited one, and no Nasdaq URL may appear in this module.
    """
    assert nasdaq_allowed({}) is False
    assert nasdaq_allowed({"PYTH": KEY}) is False
    import tbot.data.spot as spot_module
    with open(spot_module.__file__) as fh:
        source = fh.read()
    # The host is named in prose, where the reason it is refused is recorded.
    # What must not exist is a URL: a reader that could actually call it.
    assert "https://api.nasdaq.com" not in source
    assert "http://api.nasdaq.com" not in source


def test_the_pinned_feed_is_the_us_equity_one_verified_against_the_endpoint():
    """The id is 32 bytes of hex and the symbol is the US equity, not the index."""
    assert len(PYTH_TSLA_FEED_ID) == 64
    assert int(PYTH_TSLA_FEED_ID, 16) > 0
    assert PYTH_SYMBOL == "Equity.US.TSLA/USD"


def test_a_quote_reports_its_own_age_signed_so_a_future_stamp_is_visible():
    q = PythQuote(price=360.495, conf=0.03, at=NOW, feed_id=PYTH_TSLA_FEED_ID)
    assert q.stamp_age_s(NOW + dt.timedelta(seconds=30)) == pytest.approx(30.0)
    assert q.stamp_age_s(NOW - dt.timedelta(seconds=30)) == pytest.approx(-30.0)
