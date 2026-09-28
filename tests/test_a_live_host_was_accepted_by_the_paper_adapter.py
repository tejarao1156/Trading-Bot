"""A live host was accepted by the paper adapter (design RM-E, rows I24/I25).

``webull.py`` pins the adapter to ``PAPER_ENDPOINTS`` and says "a real-money
host belongs here only by a reviewed change to this line, never by a file".
RM-E adds the live row's host as a **separate, separately reviewed** constant,
``LIVE_ENDPOINTS``, and an ``allowed_endpoints`` keyword that defaults to
``PAPER_ENDPOINTS``. These tests pin the ways that could go wrong:

* the live host ending up in the paper set (or the sets overlapping);
* a construction that did not name the live set reaching the live host;
* the live set being pointed at any other host, or widened by a caller;
* real-money orders being stamped with the paper venue label (or paper orders
  with the live one), which is the "provenance blends" failure.

Nothing here places, previews or cancels an order: the venue is the scripted
fake at the ``orders=`` seam and the SDK client is never built.
"""
import pytest

from tbot.broker.base import BrokerError, OrderStatus
from tbot.broker.webull import (
    DEFAULT_ENDPOINT,
    LIVE_ENDPOINT,
    LIVE_ENDPOINTS,
    LIVE_VENUE_LABEL,
    PAPER_ENDPOINTS,
    VENUE,
    WebullBroker,
    client_order_id,
)
from tests.test_webull_broker import TRADING_TS, FakeVenue, detail, intent

FAKE = dict(app_key="fake-key", app_secret="fake-secret", account_id="ACC-FAKE")
LIVE = dict(FAKE, endpoint=LIVE_ENDPOINT, allowed_endpoints=LIVE_ENDPOINTS,
            venue_label=LIVE_VENUE_LABEL)


def test_the_live_host_is_reachable_only_through_the_live_row():
    assert sorted(PAPER_ENDPOINTS) == [DEFAULT_ENDPOINT]
    assert sorted(LIVE_ENDPOINTS) == ["api.webull.com"]
    assert LIVE_ENDPOINT == "api.webull.com"
    assert PAPER_ENDPOINTS.isdisjoint(LIVE_ENDPOINTS), (
        "one host in both sets and the paper adapter can trade real money")
    # A construction that names nothing reaches the live host: refused.
    with pytest.raises(BrokerError):
        WebullBroker(**FAKE, endpoint=LIVE_ENDPOINT)
    # Named explicitly, with its own label, it builds -- and is the live host.
    assert WebullBroker(**LIVE)._endpoint == LIVE_ENDPOINT


@pytest.mark.parametrize("host", [
    "api.webull.com",
    "API.WEBULL.COM",
    "  api.webull.com  ",
    "https://api.webull.com",
])
def test_a_live_host_was_accepted_by_the_paper_row(host):
    with pytest.raises(BrokerError):
        WebullBroker(**FAKE, endpoint=host)
    with pytest.raises(BrokerError):
        WebullBroker(**FAKE, endpoint=host, allowed_endpoints=PAPER_ENDPOINTS)


def test_the_paper_refusal_still_says_what_it_said_before():
    """Requirement zero: the default refusal is byte-for-byte today's."""
    with pytest.raises(BrokerError) as info:
        WebullBroker(**FAKE, endpoint="evil.example.com")
    assert str(info.value) == (
        "webull: endpoint 'evil.example.com' is not a paper host "
        "(api.sandbox.webull.com); this adapter is registered "
        "real_money=False and a file may not point it at a real market")


@pytest.mark.parametrize("host", [
    DEFAULT_ENDPOINT,
    "evil.example.com",
    "https://api.webull.com",
    "api.webull.com.evil.example.com",
    "",
    "   ",
])
def test_a_file_could_point_the_live_row_at_another_host(host):
    with pytest.raises(BrokerError):
        WebullBroker(**dict(LIVE, endpoint=host))


def test_the_live_row_accepts_the_live_host_in_any_case_and_padding():
    broker = WebullBroker(**dict(LIVE, endpoint="  API.WEBULL.COM "))
    assert broker._endpoint == LIVE_ENDPOINT


@pytest.mark.parametrize("allowed", [
    PAPER_ENDPOINTS | LIVE_ENDPOINTS,
    frozenset({"evil.example.com"}),
    LIVE_ENDPOINTS | {"evil.example.com"},
    PAPER_ENDPOINTS | {"evil.example.com"},
    frozenset(),
    "api.webull.com",
    None,
    42,
])
def test_a_caller_widened_the_allowed_hosts(allowed):
    """Only the two reviewed sets are accepted, exactly. A union, a subset, a
    string, or anything else is refused -- so a caller cannot smuggle in a
    third host, or make one adapter valid for both markets."""
    with pytest.raises(BrokerError):
        WebullBroker(**FAKE, endpoint=DEFAULT_ENDPOINT, allowed_endpoints=allowed)
    with pytest.raises(BrokerError):
        WebullBroker(**FAKE, endpoint=LIVE_ENDPOINT, allowed_endpoints=allowed)
    # With the label that would otherwise satisfy the live pairing, so the
    # refusal is the set's own and not the label check's.
    with pytest.raises(BrokerError):
        WebullBroker(**FAKE, endpoint=LIVE_ENDPOINT, allowed_endpoints=allowed,
                     venue_label=LIVE_VENUE_LABEL)


def test_a_refusal_never_names_a_credential():
    with pytest.raises(BrokerError) as info:
        WebullBroker(**dict(LIVE, endpoint="evil.example.com"))
    text = str(info.value)
    for secret in ("fake-key", "fake-secret", "ACC-FAKE"):
        assert secret not in text


def test_the_live_adapter_stamped_fills_as_paper():
    """The live host with the paper label would record real-money fills under
    ``webull`` and blend them into the paper evidence (design section 2.3,
    'Provenance never blends')."""
    with pytest.raises(BrokerError):
        WebullBroker(**dict(LIVE, venue_label=VENUE))
    with pytest.raises(BrokerError):
        WebullBroker(**{k: v for k, v in LIVE.items() if k != "venue_label"})
    with pytest.raises(BrokerError):
        WebullBroker(**dict(LIVE, venue_label="webull-live-2"))


def test_the_paper_adapter_stamped_fills_as_live():
    with pytest.raises(BrokerError):
        WebullBroker(**FAKE, endpoint=DEFAULT_ENDPOINT,
                     venue_label=LIVE_VENUE_LABEL)
    for label in ("", "   ", None):
        with pytest.raises(BrokerError):
            WebullBroker(**FAKE, endpoint=DEFAULT_ENDPOINT, venue_label=label)


def test_the_live_label_reached_the_orders_it_placed():
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.42)])
    ticks = iter(range(10_000))
    broker = WebullBroker(**LIVE, orders=venue, clock=lambda: TRADING_TS,
                          monotonic=lambda: float(next(ticks)),
                          sleep=lambda _s: None)
    order = broker.submit(intent(), "entry|k")
    assert broker.venue == LIVE_VENUE_LABEL
    assert order is not None and order.status is OrderStatus.FILLED
    assert order.venue == LIVE_VENUE_LABEL
    assert broker._sdk_client is None, "the fake seam was used; no SDK client"
    assert venue.placed[0]["client_order_id"] == client_order_id("entry|k")


def test_the_paper_label_is_still_the_class_attribute_and_the_default():
    assert WebullBroker.venue == VENUE == "webull"
    assert WebullBroker(**FAKE, endpoint=DEFAULT_ENDPOINT).venue == "webull"


def test_the_reviewed_constants_agree_with_the_money_module():
    """``tbot.money`` cannot import the broker and the broker does not import
    it, so the two spellings of the live label are pinned to each other."""
    from tbot import money
    assert LIVE_VENUE_LABEL == money.DEFAULT_LIVE_VENUE
