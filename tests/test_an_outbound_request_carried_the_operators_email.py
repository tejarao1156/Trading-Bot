"""The bot told nine kinds of third party who runs it.

CLAUDE.md: "Outbound requests carry no identity. No email address, name,
account id or other personal identifier goes into a User-Agent, URL, header or
payload sent to a third party."

What was found on 3 Oct 2026, read off the tree and not off a report: the
operator's address was in the User-Agent of the stockanalysis quote client
(every cycle), Pyth, Treasury, both stockanalysis bar clients, sec.gov, the
Tesla IR feed and the backfill script; the operator's GitHub repository URL
was in the agent sent to about sixteen news publishers and in the
``HTTP-Referer`` sent to OpenRouter.

Every request below is made by a client built exactly as the code builds it,
through a fake transport that records the request, so the headers asserted on
are the ones that would have gone on the wire.

The agent strings were re-probed live on Sat 3 Oct 2026, 01:35-01:36 ET (one
GET per host, no identity sent). The measurement lives here, because the notes
it came from are deleted once a task merges. Result, by agent:

    host(s)                                  neutral Mozilla agent   project agent
    sec_edgar, cnbc, marketwatch,            200                     200
      seeking_alpha, electrek, teslarati,
      investing_com, benzinga, inside_evs,
      cleantechnica, not_a_tesla_app,
      stocktwits, nasdaq_halts, nhtsa (3),
      ir_tesla, stockanalysis_quote,
      pyth_hermes, treasury_rates,
      pr_newswire, motley_fool
    globe_newswire                           000 (connection reset)  200
    bing_news                                200, 1,666 B RSS        200, 361 B HTML

Agents: neutral Mozilla = ``Mozilla/5.0 (compatible; research-check)``; project
= ``TSLA-PaperBot/0.1 (research)``. So the project agent is the default, and
bing_news alone gets the neutral Mozilla one. ir.tesla.com's edge refuses an
agent that names github.com or gitlab.com (measured separately, 2026-09-20).

Two kinds of test live here. The first builds each client and sends through its
raw ``httpx.Client``; the second drives the client's own public methods
(``fetch``, ``closes``, ``refresh``, ``call``), because a header added inside a
method never touches the raw client. An extra ``From:`` header assembled at
run time inside ``StockAnalysisQuoteClient.fetch`` passed 109 tests before the
second kind existed.
"""
import contextlib
import json
import re
import runpy
from pathlib import Path

import httpx
import pytest
from _permissive_gate import PermissiveTestGate

from tbot.data import fetch as fetch_module
from tbot.data.fetch import (
    BOT_USER_AGENT,
    BROWSER_COMPATIBLE_USER_AGENT,
    DEFAULT_USER_AGENT,
    SEC_USER_AGENT,
    Fetcher,
)
from tbot.data.sources import IR_TESLA_USER_AGENT, NEWS_SOURCES
from tbot.ops.health import SourceRegistry

ROOT = Path(__file__).resolve().parents[1]

# What identifies the operator. Matched case-insensitively against anything
# that is sent, and against the source that builds what is sent.
IDENTITY = re.compile(r"aiteam|wybe\.ai|tejarao|@", re.IGNORECASE)
CODE_HOSTS = ("github.com", "gitlab.com", "bitbucket.org")


def _assert_anonymous(label: str, headers) -> None:
    for name, value in dict(headers).items():
        assert not IDENTITY.search(str(value)), (
            f"{label} sends {name}: {value!r}, which identifies the operator")
        lowered = str(value).lower()
        for host in CODE_HOSTS:
            assert host not in lowered, (
                f"{label} sends {name}: {value!r}, which names {host}")


@pytest.fixture()
def wire(monkeypatch):
    """Record every request any real ``httpx.Client`` would have sent."""
    sent: list[httpx.Request] = []

    def handle(self, request):
        sent.append(request)
        return httpx.Response(200, json={}, request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    return sent


def test_the_two_agent_strings_are_defined_once_and_name_no_one():
    assert BOT_USER_AGENT == "TSLA-PaperBot/0.1 (research)"
    assert BROWSER_COMPATIBLE_USER_AGENT == "Mozilla/5.0 (compatible; research-check)"
    assert DEFAULT_USER_AGENT == BOT_USER_AGENT
    for agent in (BOT_USER_AGENT, BROWSER_COMPATIBLE_USER_AGENT):
        _assert_anonymous("the shared agent", {"User-Agent": agent})


def test_an_outbound_request_carried_the_operators_email(wire):
    """Every client the bot builds, on the wire."""
    from tbot.data.bars import (
        StockAnalysisBarClient,
        StockAnalysisIntradayClient,
        YahooBarClient,
    )
    from tbot.data.quote import StockAnalysisQuoteClient
    from tbot.data.rates import TreasuryRates
    from tbot.data.spot import PythSpotClient

    built = {
        "quote (stockanalysis)": StockAnalysisQuoteClient()._http(),
        "spot (pyth)": PythSpotClient()._http(),
        "rates (treasury)": TreasuryRates()._client,
        "bars (stockanalysis daily)": StockAnalysisBarClient()._client,
        "bars (stockanalysis intraday)": StockAnalysisIntradayClient()._client,
        "bars (yahoo)": YahooBarClient()._client,
    }
    for client in built.values():
        client.get("https://example.test/x")
    assert len(wire) == len(built), "a client did not reach the recording transport"
    for label, request in zip(built, wire, strict=True):
        _assert_anonymous(label, request.headers)
    # The agent is the shared one, not a private copy that can drift. All six,
    # Yahoo's included: it is off by default, but the day it is switched on it
    # must not be running an agent nobody measured against it.
    for label, request in zip(built, wire, strict=True):
        assert request.headers["User-Agent"] == BOT_USER_AGENT, label


def _poll(fetcher, spec):
    """The call path the bot takes: ``fetch_news`` submits ``_poll_one``."""
    import datetime as dt

    from tbot.data.sources import _poll_one

    now = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)
    # The fake body is not a feed; what is asserted is the request.
    with contextlib.suppress(Exception):
        _poll_one(fetcher, spec, now)


def test_the_news_fetcher_sends_no_identity_to_any_source(wire):
    f = Fetcher(registry=SourceRegistry())
    try:
        for spec in NEWS_SOURCES:
            wire.clear()
            _poll(f, spec)
            assert wire, f"{spec.name}: nothing reached the transport"
            _assert_anonymous(spec.name, wire[-1].headers)
            # Anonymity alone is also true of a fetcher that ignores the
            # spec's headers, so the agent actually sent is pinned too.
            expected = (BROWSER_COMPATIBLE_USER_AGENT if spec.name == "bing_news"
                        else BOT_USER_AGENT)
            assert wire[-1].headers["User-Agent"] == expected, spec.name
    finally:
        f.close()
    assert SEC_USER_AGENT == BOT_USER_AGENT
    assert IR_TESLA_USER_AGENT == BOT_USER_AGENT


def test_the_news_fetcher_puts_each_sources_own_agent_on_the_wire(wire):
    """What reaches the transport, not what the spec says.

    Every agent but one is the same string, so a fetcher that dropped the
    per-request headers would still send an anonymous, correct-looking agent to
    fifteen sources. The one source that differs, bing_news, is the witness:
    it answers the project-name agent with an HTML page, so it must be sent the
    browser-compatible one. A fetcher that ignores ``spec.headers``, or a spec
    that loses its exception, sends bing the default and this fails.
    """
    f = Fetcher(registry=SourceRegistry())
    on_the_wire = {}
    try:
        for spec in NEWS_SOURCES:
            wire.clear()
            _poll(f, spec)
            assert wire, f"{spec.name}: nothing reached the transport"
            on_the_wire[spec.name] = wire[-1].headers["User-Agent"]
    finally:
        f.close()
    assert on_the_wire["bing_news"] == BROWSER_COMPATIBLE_USER_AGENT
    others = {n: a for n, a in on_the_wire.items() if n != "bing_news"}
    assert set(others.values()) == {BOT_USER_AGENT}, others


def test_a_per_request_agent_overrides_the_clients_default_on_the_wire(wire):
    """Every source's header path, with an agent no default can equal.

    The shipped specs cannot tell "headers were sent" from "the default was
    sent", because the two are the same string for all but one of them. Give
    each spec a sentinel and the difference is visible: whatever the spec
    carries must be what the transport sees, for sec_edgar and ir_tesla (which
    state their agent explicitly) as for the rest.
    """
    import dataclasses

    f = Fetcher(registry=SourceRegistry())
    try:
        for spec in NEWS_SOURCES:
            wire.clear()
            probe = dataclasses.replace(
                spec, headers={**spec.headers, "User-Agent": f"sentinel/{spec.name}"})
            _poll(f, probe)
            assert wire, f"{spec.name}: nothing reached the transport"
            assert wire[-1].headers["User-Agent"] == f"sentinel/{spec.name}", spec.name
    finally:
        f.close()


def test_the_llm_client_sends_no_personal_referer_and_no_project_name(wire):
    """OpenRouter's ``X-Title`` and ``HTTP-Referer`` are optional attribution
    headers for its public rankings. The title used to be sent on every call as the
    project's name; it, the referer and a ``user`` field are all absent now, and
    the transport's header allow-list is why."""
    from tbot.llm.client import OpenRouterClient
    from tbot.llm.router import ModelSpec

    c = OpenRouterClient(api_key="test-key", gate=PermissiveTestGate())
    try:
        c.call(ModelSpec("m/x:free", "openrouter"), "hi")
    finally:
        c.close()
    assert wire, "the request did not reach the transport"
    request = wire[0]
    sent = {k: v for k, v in request.headers.items() if k.lower() != "authorization"}
    _assert_anonymous("openrouter", sent)
    assert "x-title" not in request.headers
    assert "http-referer" not in request.headers
    assert "user" not in json.loads(request.content), "no user field in the body"
    _assert_anonymous("openrouter body", {"body": request.content.decode()})


def _assert_request_anonymous(label: str, request: httpx.Request) -> None:
    """Header, URL and body of one recorded request."""
    from urllib.parse import unquote_plus

    _assert_anonymous(label, request.headers)
    # A query string is percent-encoded on the wire: `@` is `%40`, so an address
    # in a parameter does not match the pattern until it is decoded. Check both.
    url = str(request.url)
    _assert_anonymous(label + " url", {"url": url})
    _assert_anonymous(label + " url (decoded)", {"url": unquote_plus(url)})
    body = request.content.decode("utf-8", "replace")
    _assert_anonymous(label + " body", {"body": body})
    _assert_anonymous(label + " body (decoded)", {"body": unquote_plus(body)})


def _drive_every_client_method(wire) -> dict[str, list[httpx.Request]]:
    """Call each client's own public method, as the bot does, and sort what the
    transport recorded by the client that made it.

    The raw ``httpx.Client`` is never touched here: the point is the headers,
    URL and body a method assembles on its own.
    """
    import datetime as dt

    from tbot.data.bars import (
        StockAnalysisBarClient,
        StockAnalysisIntradayClient,
        YahooBarClient,
    )
    from tbot.data.quote import StockAnalysisQuoteClient
    from tbot.data.rates import TreasuryRates
    from tbot.data.spot import PythSpotClient
    from tbot.llm.catalog import fetch_free_models
    from tbot.llm.client import OpenRouterClient
    from tbot.llm.decision import Choice, DecisionClient, DecisionRequest
    from tbot.llm.hours import Use
    from tbot.llm.pinned import PINNED
    from tbot.llm.router import ModelSpec

    now = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)
    seen: dict[str, list[httpx.Request]] = {}

    def run(label, call, closer=None):
        wire.clear()
        # The fake body is `{}`, so parsing fails; what is asserted is the request.
        with contextlib.suppress(Exception):
            call()
        if closer is not None:
            with contextlib.suppress(Exception):
                closer()
        seen[label] = list(wire)

    quote = StockAnalysisQuoteClient()
    run("quote (stockanalysis) fetch", lambda: quote.fetch("TSLA", now=now), quote.close)
    daily = StockAnalysisBarClient()
    run("bars (stockanalysis daily) closes",
        lambda: daily.closes("TSLA", now=now), daily.close)
    intraday = StockAnalysisIntradayClient()
    run("bars (stockanalysis intraday) fetch",
        lambda: intraday.fetch("TSLA", now=now), intraday.close)
    yahoo = YahooBarClient()
    run("bars (yahoo) fetch", lambda: yahoo.fetch("TSLA"), yahoo.close)
    # A fake key: with none, fetch() asks nothing, and this client also makes a
    # directory lookup before the price call, so both requests are recorded.
    pyth = PythSpotClient(key="fake-key-for-the-wire-test")
    run("spot (pyth) fetch", lambda: pyth.fetch(now), pyth.close)
    rates = TreasuryRates()
    run("rates (treasury) refresh", lambda: rates.refresh(year=2026), rates.close)
    llm = OpenRouterClient(api_key="fake-key-for-the-wire-test", gate=PermissiveTestGate())
    run("llm (openrouter) call",
        lambda: llm.call(ModelSpec("m/x:free", "openrouter"), "hello"), llm.close)
    run("llm (openrouter) catalogue", lambda: fetch_free_models(api_key="fake-key"))
    # The decision model has its own client and its own body; it gets the same scan.
    decision = DecisionClient(api_key="fake-key-for-the-wire-test",
                              gate=PermissiveTestGate())
    run("llm (decision) send",
        lambda: decision.send(DecisionRequest(
            PINNED["typesafe/jev-1.13-20260917"], Use.NEWS, "wire-test",
            "TSLA headline: deliveries beat expectations",
            {"direction": Choice("which way", {"up": "rises", "down": "falls"})})),
        decision.close)

    fetcher = Fetcher(registry=SourceRegistry())
    try:
        for spec in NEWS_SOURCES:
            run(f"news ({spec.name}) poll", lambda spec=spec: _poll(fetcher, spec))
    finally:
        fetcher.close()
    return seen


def test_a_header_built_inside_a_client_method_slipped_past_the_wire_test(wire):
    """The real methods, not the raw client.

    The per-client test above calls ``client.get`` on the underlying
    ``httpx.Client``, so anything a method adds on its own never reaches it. A
    ``From:`` header assembled at run time inside
    ``StockAnalysisQuoteClient.fetch`` (no literal address to find in the
    source) passed all 109 tests. This drives ``fetch``, ``closes``,
    ``refresh``, ``call`` and the news ``_poll_one`` for every client the bot
    builds and holds the header, URL and body of every request to the same rule.
    """
    seen = _drive_every_client_method(wire)
    total = 0
    for label, requests in seen.items():
        assert requests, f"{label}: the method sent nothing, so nothing was checked"
        for request in requests:
            _assert_request_anonymous(label, request)
            total += 1
    # Pyth asks the directory and then the price; Treasury follows an empty year
    # file with the previous year's. A client that quietly stopped making its
    # second request would shrink this.
    assert len(seen["spot (pyth) fetch"]) == 2, seen["spot (pyth) fetch"]
    assert len(seen["rates (treasury) refresh"]) >= 2
    assert total >= 8 + len(NEWS_SOURCES) + 2


def test_a_client_method_sends_the_shared_agent_not_a_private_copy(wire):
    """Anonymity is also true of a method that invents its own agent string."""
    seen = _drive_every_client_method(wire)
    for label, requests in seen.items():
        if label.startswith(("llm", "news")):
            continue  # OpenRouter sends the library default; news pins per source
        for request in requests:
            assert request.headers["User-Agent"] == BOT_USER_AGENT, label


def test_the_backfill_script_sends_no_identity(wire):
    mod = runpy.run_path(str(ROOT / "scripts" / "backfill_opening_drive.py"),
                         run_name="not_main")
    # The fake body is empty; the request is what is asserted.
    with contextlib.suppress(Exception):
        mod["_fetch_daily_bars"]("TSLA", "1y")
    assert wire, "the backfill script did not reach the transport"
    _assert_anonymous("backfill_opening_drive", wire[0].headers)
    assert wire[0].headers["User-Agent"] == BOT_USER_AGENT


# ---------------------------------------------------------------- the tree
# Not outbound, so allowed to keep the strings: the launchd label and the
# machine's own file paths printed into a plist template.
WHITELIST = (
    re.compile(r"ai\.wybe\.tbot"),
    re.compile(r"/Users/[^\s<\"']*"),
)


def _scannable():
    for base in ("src", "scripts"):
        for path in sorted((ROOT / base).rglob("*")):
            if path.is_file() and path.suffix in (
                    ".py", ".html", ".js", ".txt", ".md", ".json", ".toml"):
                yield path


def test_the_source_tree_still_names_the_operator_where_a_header_is_built():
    pattern = re.compile(r"aiteam|wybe\.ai|tejarao", re.IGNORECASE)
    offenders = []
    for path in _scannable():
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            scrubbed = line
            for allowed in WHITELIST:
                scrubbed = allowed.sub("", scrubbed)
            if pattern.search(scrubbed):
                offenders.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()[:100]}")
    assert not offenders, (
        "the operator's email, domain or handle is in the source tree:\n"
        + "\n".join(offenders))


def test_a_per_host_agent_exception_has_no_identity():
    """The per-host exceptions live on the specs. Each carries no identity,
    and the only one allowed to differ from the default is bing_news."""
    overriding = {s.name: s.headers["User-Agent"]
                  for s in NEWS_SOURCES if s.headers.get("User-Agent")}
    for name, agent in overriding.items():
        _assert_anonymous(f"the {name} spec", {"User-Agent": agent})
    different = sorted(n for n, a in overriding.items() if a != BOT_USER_AGENT)
    assert different == ["bing_news"], different
    assert overriding["bing_news"] == BROWSER_COMPATIBLE_USER_AGENT


def test_fetch_module_defines_no_second_copy_of_the_agent_strings():
    """One place. A literal agent string elsewhere in src is a copy that drifts."""
    text = Path(fetch_module.__file__).read_text()
    assert text.count('"TSLA-PaperBot/0.1 (research)"') == 1
    offenders = []
    for path in (ROOT / "src").rglob("*.py"):
        if path.name == "fetch.py":
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if ('"User-Agent": "' in line or "'User-Agent': '" in line
                    or '_UA = "' in line):
                offenders.append(f"{path.relative_to(ROOT)}:{n}")
    assert not offenders, offenders
