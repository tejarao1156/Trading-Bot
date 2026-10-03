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

The agent strings were re-probed live (one GET per host, no identity sent) and
the table is in ``docs/audit/research/ident-1-probe.txt``. The lessons that
stay: ir.tesla.com's edge refuses an agent that names github.com or gitlab.com,
and bing_news answers the project-name agent with an HTML page instead of RSS.
"""
import contextlib
import re
import runpy
from pathlib import Path

import httpx
import pytest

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
    # The agent is the shared one, not a private copy that can drift.
    for label, request in list(zip(built, wire, strict=True))[:5]:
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


def test_the_llm_client_sends_no_personal_referer_and_a_project_name_title(wire):
    from tbot.llm.client import OpenRouterClient

    c = OpenRouterClient(api_key="test-key")
    try:
        c._post({"model": "m", "messages": [{"role": "user", "content": "hi"}]}, 5.0)
    finally:
        c.close()
    assert wire, "the request did not reach the transport"
    request = wire[0]
    sent = {k: v for k, v in request.headers.items() if k.lower() != "authorization"}
    _assert_anonymous("openrouter", sent)
    assert request.headers.get("x-title") == "TSLA-PaperBot"
    assert "github" not in request.headers.get("http-referer", "").lower()
    _assert_anonymous("openrouter body", {"body": request.content.decode()})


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
