"""OPS-D2: what the venue actually answered was dropped from the record.

``WebullBroker.submit`` chained the exception its place call raised (``raise
BrokerError(...) from failure``) and then logged and raised only its own
sentence: "was sent and its outcome is unknown". Chaining keeps the cause for a
debugger and for nobody who reads a log, a cycle's errors or the refusal table.
On 6 Oct 2026 a flatten went out at about 16:00:06, after the bell, and was
never settled; what the venue said at the place call is unknown to this day,
because it was never written down.

The line, and the BrokerError the engine files in the cycle's errors (and so in
the rejection table and on the page), must carry the original exception's class
and message -- redacted, because an HTTP client's exception can echo a request
and the request carries a signature.

Nothing here touches a network: the venue is the scripted fake the adapter's own
tests use.
"""
import logging

import pytest

from tbot.broker.base import BrokerError
from tbot.broker.webull import WebullBroker, _failure_cause
from tests.test_webull_broker import TRADING_TS, FakeVenue, detail, intent

KEY = "WBKEY-ab12cd34ef56"
SECRET = "WBSECRET-9z8y7x6w5v4u"
ACCOUNT = "ACC-0099887766"


def _adapter(venue: FakeVenue) -> WebullBroker:
    """The adapter on a scripted venue, with credentials long enough to be
    recognised by value and a clock that advances a second a call, so every
    deadline is reachable."""
    ticks = iter(range(10_000))
    return WebullBroker(
        app_key=KEY, app_secret=SECRET, account_id=ACCOUNT,
        endpoint="api.sandbox.webull.com", orders=venue,
        clock=lambda: TRADING_TS,
        monotonic=lambda: float(next(ticks)), sleep=lambda _s: None)


def test_the_unsettled_order_log_kept_the_original_exception(caplog):
    """The place call raised, every poll failed and the cancel was refused: the
    order may exist and cannot be read. The line and the event say why."""
    venue = FakeVenue(
        place=ConnectionError(
            "HTTPSConnectionPool(host='api.sandbox.webull.com', port=443): "
            "Read timed out. (read timeout=2.0) while placing order"),
        details=[RuntimeError("detail unreadable")],
        cancel=RuntimeError("cancel refused: 417 Order not present"))
    adapter = _adapter(venue)

    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"), \
            pytest.raises(BrokerError) as caught:
        adapter.submit(intent(), "entry|k")

    event = str(caught.value)
    assert "outcome is unknown" in event, event
    assert "ConnectionError" in event and "Read timed out" in event, (
        f"the event dropped the original exception: {event}")
    assert isinstance(caught.value.__cause__, ConnectionError)

    lines = [r.getMessage() for r in caplog.records
             if "could not be settled" in r.getMessage()]
    assert len(lines) == 1, [r.getMessage() for r in caplog.records]
    assert "ConnectionError" in lines[0] and "Read timed out" in lines[0], (
        f"the log line dropped the original exception: {lines[0]}")


@pytest.mark.parametrize("echoed, leaks", [
    (f"POST https://api.sandbox.webull.com/openapi/trade/order/place"
     f"?x-signature=SIGNEDVALUE123&app_key={KEY}&t=99 failed",
     ["SIGNEDVALUE123", KEY, "t=99"]),
    (f"x-app-key: {KEY} secret={SECRET} account {ACCOUNT}",
     [KEY, SECRET, ACCOUNT]),
    ("Authorization: Bearer abcDEF123456.tok", ["abcDEF123456"]),
    ("headers={'Authorization': 'Bearer abcDEF123456.tok', "
     "'x-signature': 'SIG999'}", ["abcDEF123456", "SIG999"]),
    ("Authorization: Basic dXNlcjpwYXNz", ["dXNlcjpwYXNz"]),
    ("a bare Bearer abcDEF123456.tok in a message", ["abcDEF123456"]),
    ("password=hunter2 token: tok123 \"secret\": \"shh\"",
     ["hunter2", "tok123", "shh"]),
])
def test_the_cause_never_carries_a_credential_or_a_signed_url(echoed, leaks):
    """The exception text is redacted before it is written anywhere.

    Each case is short enough to sit well inside the 200-character clip, which
    matters: a leak that happens to fall past the clip would pass an assertion
    made on a long string and still be a leak the day the message is shorter.
    """
    cause = _failure_cause(RuntimeError(echoed), (KEY, SECRET, ACCOUNT))

    assert "…" not in cause, f"the case was clipped, so it proves nothing: {cause!r}"
    for leaked in leaks:
        assert leaked not in cause, f"{leaked!r} leaked into {cause!r}"
    assert cause.startswith("RuntimeError: "), cause


def test_the_host_and_path_of_a_failed_request_are_kept_because_they_are_the_use():
    cause = _failure_cause(RuntimeError(
        "POST https://api.sandbox.webull.com/openapi/trade/order/place"
        "?x-signature=SIGNEDVALUE123 failed: Read timed out"))
    assert "api.sandbox.webull.com/openapi/trade/order/place" in cause, cause
    assert "Read timed out" in cause, cause


def test_the_adapters_own_secrets_are_redacted_from_the_event_and_the_log(caplog):
    venue = FakeVenue(
        place=RuntimeError(f"gateway error for key {KEY} on account {ACCOUNT}"),
        details=[RuntimeError("unreadable")],
        cancel=RuntimeError("refused"))
    adapter = _adapter(venue)

    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"), \
            pytest.raises(BrokerError) as caught:
        adapter.submit(intent(), "entry|k2")

    everything = str(caught.value) + " ".join(r.getMessage() for r in caplog.records)
    for secret in (KEY, SECRET, ACCOUNT):
        assert secret not in everything, f"{secret!r} was written to the record"
    assert "gateway error" in str(caught.value)


def test_the_cause_is_bounded_and_a_message_with_no_exception_says_so(caplog):
    long_text = "x" * 5000
    cause = _failure_cause(RuntimeError(long_text))
    assert len(cause) <= 200 and cause.endswith("…")

    # Nothing raised: the place was answered and the order simply never
    # finished inside the budget, and the cancel was never confirmed.
    venue = FakeVenue(place=detail("SUBMITTED"),
                      details=[detail("SUBMITTED")])
    adapter = _adapter(venue)
    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"), \
            pytest.raises(BrokerError) as caught:
        adapter.submit(intent(), "entry|k3")
    assert "nothing raised" in str(caught.value), str(caught.value)


def test_an_exception_that_cannot_be_read_still_gives_a_line():
    class Hostile(Exception):
        def __str__(self):
            raise RuntimeError("no str for you")

    assert _failure_cause(Hostile()) == "Hostile: <unreadable>"


def test_a_settled_order_is_not_given_a_cause():
    """The counter-case: an order that reached a terminal state is returned
    exactly as before, and the new text is on the unsettled path alone."""
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.41)])
    order = _adapter(venue).submit(intent(), "entry|k4")
    assert order.is_terminal and order.fills
