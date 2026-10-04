"""A test that dials a third party fails, even when the code under test swallows the error.

Measured on ``f98a6f6`` with a pytest plugin that patched ``socket.socket.connect``
and ``getaddrinfo`` over the whole suite: 34 distinct tests in 8 files reached
stockanalysis.com or one of the 18 news hosts. Every connection failed, every
fetcher in this code treats a failed connection as an outage by design, and so
every one of those tests passed -- on a network that was not there. On a machine
that answered, they would have behaved differently, and under neither were they
testing what their names claimed.

``tests/conftest.py`` now refuses every non-loopback connection and fails the test
that made it, naming the host. Refusing alone changes nothing (the fetchers
swallow the ``OSError``), so the failing half is what these tests hold in place.

The guard lives in the one conftest, which ``test_money_suite_isolation`` and
``test_webull_chain_suite_isolation`` also copy into a scratch tree; the nested run
below does the same, so it also proves the copy has no import it cannot satisfy.
"""
from __future__ import annotations

import inspect
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests import conftest as suite_conftest
from tests import offline_support
from tests.conftest import is_loopback_address
from tests.offline_support import load_tolerant_timeout

REPO = Path(__file__).resolve().parents[1]

_INNER = '''
import socket
import pytest


def test_swallowed_create_connection():
    try:
        socket.create_connection(("203.0.113.9", 80), timeout=1)
    except OSError:
        pass                       # exactly what every fetcher in tbot does


def test_a_host_name_is_recorded_by_name_before_any_lookup():
    # `.invalid` never resolves, so without the name-level check this dial dies in
    # DNS, raises an OSError the code swallows, and nothing is ever recorded.
    try:
        socket.create_connection(("news.example.invalid", 443), timeout=1)
    except OSError:
        pass


def test_swallowed_connect():
    s = socket.socket()
    try:
        s.connect(("203.0.113.10", 443))
    except OSError:
        pass
    finally:
        s.close()


def test_connect_ex_returns_an_error_and_is_still_recorded():
    s = socket.socket()
    try:
        assert s.connect_ex(("203.0.113.11", 443)) != 0
    finally:
        s.close()


def test_an_ipv6_literal_is_recorded():
    s = socket.socket(socket.AF_INET6)
    try:
        s.connect(("2001:db8::7", 443, 0, 0))
    except OSError:
        pass
    finally:
        s.close()


def test_loopback_is_left_alone():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(16)
    try:
        socket.create_connection(server.getsockname(), timeout=2).close()
        plain = socket.socket()
        plain.connect(server.getsockname())
        plain.close()
        assert socket.socket().connect_ex(server.getsockname()) == 0
    finally:
        server.close()


def test_the_next_test_starts_with_nothing_recorded():
    pass


@pytest.mark.network
def test_a_network_test_is_skipped_without_the_flag():
    raise AssertionError("a network test ran without --network")
'''


_INNER_WITH_THE_FLAG = '''
import socket

import pytest


def _the_guard_is_installed() -> bool:
    # The wrappers are closures made by install_the_third_party_host_guard; the
    # originals are a C method and a function of the socket module.
    return all("install_the_third_party_host_guard" in f.__qualname__
               for f in (socket.socket.connect, socket.socket.connect_ex,
                         socket.create_connection))


def test_the_guard_is_installed_exactly_when_the_flag_is_absent(request):
    asked = request.config.getoption("--network")
    assert _the_guard_is_installed() is (not asked), (
        f"--network={asked} but the guard installed={_the_guard_is_installed()}")


@pytest.mark.network
def test_a_network_test_runs_when_the_flag_is_given():
    assert not _the_guard_is_installed()
'''


def _run_inner(tmp_path, source=_INNER, flags=()):
    root = tmp_path / "inner"
    tests = root / "tests"
    tests.mkdir(parents=True)
    # `pythonpath` in the ini, not PYTHONPATH: this checkout's path contains ':',
    # which PYTHONPATH would split.
    (root / "pytest.ini").write_text(f"[pytest]\npythonpath = {REPO / 'src'}\n")
    (tests / "conftest.py").write_text((REPO / "tests" / "conftest.py").read_text())
    (tests / "test_inner.py").write_text(source)
    report = tmp_path / "inner.xml"
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path),
           "TBOT_DATA_DIR": str(tmp_path / "data")}
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:randomly",
         "-p", "no:cacheprovider", f"--junitxml={report}", "--rootdir", str(root),
         *flags, str(tests)],
        cwd=str(root), env=env, capture_output=True, text=True,
        timeout=load_tolerant_timeout(300))
    assert report.exists(), (run.stdout[-3000:], run.stderr[-3000:])
    outcomes: dict[str, tuple[str, str]] = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        kinds = [c.tag for c in case if c.tag in ("failure", "error", "skipped")]
        text = " ".join((c.get("message") or "") + (c.text or "") for c in case)
        outcomes[case.get("name")] = (kinds[0] if kinds else "passed", text)
    return outcomes


def test_a_test_reached_a_third_party_host(tmp_path):
    """The named regression, end to end: the code under test catches the refusal and
    the test body completes, and the test still fails, naming the host.

    Without the teardown failure every one of the first five inner tests passes,
    which is the 34-test suite exactly."""
    outcomes = _run_inner(tmp_path)

    for name, host in (
            ("test_swallowed_create_connection", "203.0.113.9"),
            ("test_a_host_name_is_recorded_by_name_before_any_lookup",
             "news.example.invalid"),
            ("test_swallowed_connect", "203.0.113.10"),
            ("test_connect_ex_returns_an_error_and_is_still_recorded", "203.0.113.11"),
            ("test_an_ipv6_literal_is_recorded", "2001:db8::7")):
        kind, text = outcomes[name]
        assert kind in ("error", "failure"), (
            f"{name}: swallowing the refusal let the test pass ({kind})")
        assert host in text, f"{name}: the failure does not name the host: {text[-400:]}"

    assert outcomes["test_loopback_is_left_alone"][0] == "passed", \
        outcomes["test_loopback_is_left_alone"]
    assert outcomes["test_the_next_test_starts_with_nothing_recorded"][0] == "passed", (
        "a previous test's dial was blamed on the next test")
    assert outcomes["test_a_network_test_is_skipped_without_the_flag"][0] == "skipped"


def test_a_network_flag_left_the_guard_installed(tmp_path):
    """``--network`` is the operator asking for a live third party; a guard that stayed
    installed would refuse every connection of the tests that were just un-skipped.

    Run twice, the same inner file both times: without the flag the guard is installed and
    the marked test is skipped; with it the guard is not installed and the marked test runs
    and passes. Inverting the condition in ``pytest_configure`` fails the first run, and
    dropping it fails the second."""
    without = _run_inner(tmp_path / "plain", _INNER_WITH_THE_FLAG)
    assert without["test_the_guard_is_installed_exactly_when_the_flag_is_absent"][0] == \
        "passed", without
    assert without["test_a_network_test_runs_when_the_flag_is_given"][0] == "skipped", without

    with_flag = _run_inner(tmp_path / "flagged", _INNER_WITH_THE_FLAG, flags=("--network",))
    assert with_flag["test_the_guard_is_installed_exactly_when_the_flag_is_absent"][0] == \
        "passed", with_flag
    assert with_flag["test_a_network_test_runs_when_the_flag_is_given"][0] == "passed", with_flag


def _drive_the_guard_fixture(marker, address):
    """Run the real body of the autouse guard fixture for one pretend test and report what
    it did: ``(allowed during the test, refused, attempts recorded, teardown outcome,
    guard state afterwards)``.

    The body is called, not copied, so the branch under test is conftest's own. The
    process-wide guard state belongs to the REAL test now running, so it is saved and
    put back."""
    body = suite_conftest._no_test_reaches_a_third_party_host._get_wrapped_function()
    node = SimpleNamespace(
        nodeid="probe.py::the_pretend_test",
        get_closest_marker=lambda name: marker if name == "network" else None)
    saved_state = dict(suite_conftest._guard_state)
    saved_attempts = list(suite_conftest._guard_attempts)
    try:
        gen = body(SimpleNamespace(node=node))
        next(gen)
        allowed = suite_conftest._guard_state["allowed"]
        refused = suite_conftest._refuse(address)
        recorded = [a for a in suite_conftest._guard_attempts
                    if a[0] == "probe.py::the_pretend_test"]
        try:
            next(gen)
            teardown = "passed"
        except StopIteration:
            teardown = "passed"
        except pytest.fail.Exception as failure:
            teardown = str(failure)
        after = dict(suite_conftest._guard_state)
        return allowed, refused, len(recorded), teardown, after
    finally:
        suite_conftest._guard_state.update(saved_state)
        suite_conftest._guard_attempts[:] = saved_attempts


def test_a_test_marked_network_is_not_blamed_for_dialling():
    """The marker is the one exemption: a test that says it needs the network is let
    through and is not failed at teardown. (A marked test is skipped without ``--network``
    and runs unguarded with it, so no real run reaches this branch; the fixture body is
    driven directly.) Treating the marker as absent fails here; treating every test as
    marked fails the sibling test below."""
    allowed, refused, recorded, teardown, after = _drive_the_guard_fixture(
        object(), ("203.0.113.77", 443))
    assert allowed is True
    assert refused is False, "a test marked network was refused a connection"
    assert recorded == 0 and teardown == "passed", (recorded, teardown)
    assert after == {"test": None, "allowed": False}, "the exemption outlived its test"


def test_a_test_without_the_network_marker_is_blamed_for_dialling():
    allowed, refused, recorded, teardown, after = _drive_the_guard_fixture(
        None, ("203.0.113.77", 443))
    assert allowed is False
    assert refused is True and recorded == 1
    assert "203.0.113.77" in teardown and "dialled" in teardown, teardown
    assert after == {"test": None, "allowed": False}


@pytest.mark.parametrize("address", [
    ("127.0.0.1", 8787), ("127.1.2.3", 1), ("::1", 80, 0, 0), ("localhost", 80),
    ("LOCALHOST.", 80), ("", 80), ("0.0.0.0", 80), ("::ffff:127.0.0.1", 80, 0, 0),
    "/var/run/some.sock", b"/tmp/x.sock",
])
def test_this_machine_is_not_a_third_party(address):
    assert is_loopback_address(address) is True


@pytest.mark.parametrize("address", [
    ("93.184.216.34", 443), ("stockanalysis.com", 443), ("2001:db8::1", 443, 0, 0),
    ("10.0.0.5", 80), ("192.168.1.1", 80), ("127.0.0.1.evil.example", 80),
    ("localhost.example.com", 80), (None, 80), (), 12345, ("::ffff:8.8.8.8", 80, 0, 0),
])
def test_a_private_or_named_or_unreadable_address_is_blocked(address):
    """The guard errs towards blocking: a LAN address is another machine, a name is
    not trusted to resolve to loopback, and an address that cannot be read is not
    waved through."""
    assert is_loopback_address(address) is False


# ------------------------------------------------------------ the offline fakes
def test_the_offline_world_answers_with_an_outage_and_never_dials(offline_world):
    """The fixture is what the eight files use. Under it the three clients return what
    each returns on a failed request, and a real ``Fetcher.get`` returns a failure
    instead of reaching the host -- if any of them dialled, the suite-wide guard would
    fail THIS test at teardown."""
    from tbot.data.bars import StockAnalysisBarClient, StockAnalysisIntradayClient
    from tbot.data.fetch import Fetcher
    from tbot.data.quote import StockAnalysisQuoteClient
    from tbot.ops.health import SourceRegistry

    assert StockAnalysisQuoteClient().fetch("TSLA") is None
    intraday = StockAnalysisIntradayClient()
    daily = StockAnalysisBarClient()
    try:
        assert intraday.fetch("TSLA", interval="5m") is None
        assert daily.closes("TSLA") == []
    finally:
        intraday.close()
        daily.close()

    registry = SourceRegistry()
    registry.register("some_feed")
    fetcher = Fetcher(registry=registry, max_retries=0)
    try:
        result = fetcher.get("https://news.example.invalid/feed.xml", source="some_feed")
    finally:
        fetcher.close()
    assert not result.ok and result.body is None
    assert result.error == f"HTTP {offline_support.OUTAGE_STATUS}"


def test_an_offline_fake_answers_with_the_signature_of_the_method_it_replaces():
    """A fake that drifted from the real signature would raise ``TypeError`` inside the
    cycle, which catches it, and the test would pass on a path that never ran."""
    from tbot.data.bars import StockAnalysisBarClient, StockAnalysisIntradayClient
    from tbot.data.fetch import Fetcher
    from tbot.data.quote import StockAnalysisQuoteClient

    for real, fake in (
            (StockAnalysisQuoteClient.fetch, offline_support.an_outage_for_the_quote_client),
            (StockAnalysisIntradayClient.fetch,
             offline_support.an_outage_for_the_intraday_client),
            (StockAnalysisBarClient.closes, offline_support.an_outage_for_the_daily_client),
            (Fetcher._send, offline_support.a_refusal_from_the_fetcher)):
        want = inspect.signature(real).parameters
        got = inspect.signature(fake).parameters
        assert list(got) == list(want), (real.__qualname__, list(got), list(want))
        for name in want:
            assert got[name].kind == want[name].kind, (real.__qualname__, name)


def test_the_offline_refusal_is_the_tuple_the_real_send_gives_for_a_non_200():
    status, headers, body = offline_support.a_refusal_from_the_fetcher(
        None, "https://x.invalid/", {}, deadline=0.0)
    assert status != 200 and body is None
    assert status not in (429, 503), "those two make Fetcher.get hold off and retry"
    assert hasattr(headers, "get")
