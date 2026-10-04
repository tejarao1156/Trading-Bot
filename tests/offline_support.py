"""What a test needs to run the application's cycle without a network.

Two things live here and they are about the same mistake: a test that measures
the machine instead of the code.

``make_the_world_offline`` replaces the places the application reaches a
third party from inside a cycle with what each of them returns when the host is
down. Before it, 34 tests in 8 files ran ``Application.run_once`` on a machine
with a network, every connection failed, the code treated that as an outage by
design, and the tests passed -- on a network that was not there, and on a
different one they would have behaved differently. The guard in
``tests/conftest.py`` (``_no_test_reaches_a_third_party_host``) now fails a test
that dials out; this is the one-line way for a test whose subject is the cycle
to say "the world is down" truthfully and cheaply.

It fakes OUTAGES, never data. A fake that returned a quote would be a second
fixture for the same bar the test is already building by hand; a fake that
returned an outage is what the test was getting anyway, without the dial. A test
that wants a vendor to ANSWER keeps its own ``respx`` route and does not request
this -- the fake is opt-in per test or per file, never autouse.

``load_tolerant_timeout`` is the other half of the file: a hang guard that scales
with how busy the machine is. See its docstring.
"""
from __future__ import annotations

import os

import httpx

OUTAGE_STATUS = 502
"""The status ``Fetcher._send`` hands back for a refusal. 502 rather than 429 or
503 on purpose: those two make ``Fetcher.get`` hold the host off and retry, which
is a different path from "the host answered with an error and that is the end
of it". 502 is recorded as a failure against the breaker and the source's
health and returned without a retry, which is what a dead host did."""


def an_outage_for_the_quote_client(self, symbol: str = "TSLA", *, now=None):
    """``StockAnalysisQuoteClient.fetch`` on a failed request: ``None``."""
    return None


def an_outage_for_the_intraday_client(self, symbol: str = "TSLA", *,
                                      interval: str = "5m", now=None):
    """``StockAnalysisIntradayClient.fetch`` on a failed request: ``None``."""
    return None


def an_outage_for_the_daily_client(self, symbol: str = "TSLA", *,
                                   range_: str = "10Y", now=None):
    """``StockAnalysisBarClient.closes`` on a failed request: ``[]``."""
    return []


def a_refusal_from_the_fetcher(self, url: str, headers: dict, *, deadline: float):
    """``Fetcher._send`` on a host that answered with an error and no body.

    The real one returns ``(status, headers, None)`` for every status that is
    not 200 -- the body is only read for a 200 -- so this is the same tuple, not
    a near one.
    """
    return OUTAGE_STATUS, httpx.Headers(), None


def make_the_world_offline(monkeypatch) -> None:
    """Replace the cycle's four third-party seams with an outage.

    * ``StockAnalysisQuoteClient.fetch`` -> ``None`` (what ``Application.
      quote_reader`` returns when there is no quote this cycle);
    * ``StockAnalysisIntradayClient.fetch`` -> ``None`` (what ``get_regime``
      gets when the chart host is down);
    * ``StockAnalysisBarClient.closes`` -> ``[]`` (the realised-volatility
      baseline's daily closes; the brief named three seams and this fourth was
      found by running the seven ``run_once`` tests with the other three faked --
      ``get_regime`` still dialled stockanalysis.com for the daily series);
    * ``Fetcher._send`` -> ``(502, Headers(), None)``, which every news and
      chain poll reads as a failed source.

    ``raising`` is left at its default, so a rename of any of the three fails
    the test at setup instead of leaving a fake on a name nothing calls -- the
    shape of the ``raising=False`` defect ``disarm_the_venue`` records.
    """
    from tbot.data.bars import StockAnalysisBarClient, StockAnalysisIntradayClient
    from tbot.data.fetch import Fetcher
    from tbot.data.quote import StockAnalysisQuoteClient

    monkeypatch.setattr(StockAnalysisQuoteClient, "fetch", an_outage_for_the_quote_client)
    monkeypatch.setattr(StockAnalysisIntradayClient, "fetch",
                        an_outage_for_the_intraday_client)
    monkeypatch.setattr(StockAnalysisBarClient, "closes", an_outage_for_the_daily_client)
    monkeypatch.setattr(Fetcher, "_send", a_refusal_from_the_fetcher)


LOAD_FACTOR_FLOOR = 1.0
LOAD_FACTOR_CEILING = 6.0


def load_factor() -> float:
    """How many times busier than "one process per core" the machine is now.

    The one-minute load average over the core count, clamped to
    ``[LOAD_FACTOR_FLOOR, LOAD_FACTOR_CEILING]``. ``os.getloadavg`` does not
    exist on every platform and can raise; an unreadable load is the floor, not
    a guess in either direction.
    """
    try:
        load = os.getloadavg()[0]
    except (AttributeError, OSError):
        return LOAD_FACTOR_FLOOR
    return min(max(load / (os.cpu_count() or 1), LOAD_FACTOR_FLOOR), LOAD_FACTOR_CEILING)


def load_tolerant_timeout(base_s: float) -> float:
    """A hang guard that scales with how busy the machine is, up to six times.

    Three tests failed under load for one reason: a fixed wall-clock limit
    measured the machine, not the code. A nested ``pytest`` with
    ``timeout=300`` was refused at the AC-3 gate on 28 Sep with
    ``TimeoutExpired 300.065 s`` while ``bot_guard`` had it paused, and the
    node render helper's ``timeout=60`` is the same shape. The limit exists to
    kill a child that has hung, and a child that is merely slow because the
    machine is busy is not hung.

    This is not a loosened assertion: no test asserts on the duration, and a
    child that really hangs still dies, at ``base_s`` times at most
    ``LOAD_FACTOR_CEILING``. On a quiet machine it returns ``base_s``
    unchanged.
    """
    return base_s * load_factor()
