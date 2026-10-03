"""Eight green tests, and the first live call was a 403.

`ir_tesla` is the only first-party source the terms leave open and the newest
tier-one member. Its spec, its parser and eight unit tests were all passing
when the first real request to ``https://ir.tesla.com/rss.xml`` came back
``HTTP 403`` from ``AkamaiGHost``.

The cause was `fetch.DEFAULT_USER_AGENT`, which then ended in a
``+https://github.com/<owner>/<repo>`` URL naming the operator's repository.

Narrowed by substitution over eight strings on 2026-09-20. The rule is the
*domain* inside the string and nothing else about the format:

    ...(research; +https://github.com/<owner>/<repo>)   403
    ...(research; +https://github.com/x/y)              403
    ...(research; +https://gitlab.com/<owner>/<repo>)   403
    ...(research; +https://example.com/<owner>/<repo>)  200
    "github.com"                                        403
    "TSLA-PaperBot/0.1"                                 200

**The fix is not a disguise and this file exists to keep it from becoming
one.** The bot declares a product name. What was removed is a substring an
edge rule rejects. IDENT-1 (2026-10-03) then removed the contact address too:
CLAUDE.md says outbound requests carry no identity, and the lesson that stays
is that no agent may name a code host, which is now also true of the default.

What this would have cost if it had shipped unrun: the source is `sparse`, so
health is judged on request success -- the failures would have shown. But the
feed publishes about 20 items a year, so between quarters there is nothing to
notice missing, and the one moment it matters is the morning of a production
and deliveries release.

Run the code against live data before believing it works.
"""
import contextlib
import dataclasses
import datetime as dt

import httpx
import pytest

from tbot.data.fetch import (
    BOT_USER_AGENT,
    BROWSER_COMPATIBLE_USER_AGENT,
    DEFAULT_USER_AGENT,
    Fetcher,
)
from tbot.data.sources import (
    IR_TESLA_USER_AGENT,
    NEWS_SOURCES,
    _poll_one,
    parse_ir_tesla,
)
from tbot.ops.health import SourceRegistry

SPEC = next(s for s in NEWS_SOURCES if s.name == "ir_tesla")

# Every domain measured to trigger the block.
BLOCKED_SUBSTRINGS = ("github.com", "gitlab.com")

NOW = dt.datetime(2026, 10, 5, 14, 0, tzinfo=dt.UTC)


@pytest.fixture()
def wire(monkeypatch):
    """Record every request a real ``httpx.Client`` would have put on the wire."""
    sent: list[httpx.Request] = []

    def handle(self, request):
        sent.append(request)
        return httpx.Response(200, content=b"<rss/>", request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    return sent


def _on_the_wire(wire, spec) -> httpx.Request:
    """Poll one spec through the call path the bot uses and return the request."""
    wire.clear()
    f = Fetcher(registry=SourceRegistry())
    try:
        with contextlib.suppress(Exception):  # the body is not a feed
            _poll_one(f, spec, NOW)
    finally:
        f.close()
    assert wire, f"{spec.name}: nothing reached the transport"
    return wire[-1]


def test_the_default_user_agent_was_403ed_by_the_only_first_party_source(wire):
    """The spec states its agent itself, and that agent is what is sent.

    The default was once the string ir.tesla.com answered with HTTP 403, and the
    only first-party tier-one source went quiet. Today the default is safe, and
    the spec still carries its own so a future edit to the default cannot
    silence this source again.

    Read off the wire, in two parts, because the spec and the default are the
    same string today and a spec-only assertion cannot tell the difference. (1)
    The request the bot makes for ir_tesla carries the spec's agent. (2) With a
    spec agent no default can equal, that agent, and not the client's default,
    is what arrives: a fetcher that dropped the spec's headers fails here.
    """
    sent = SPEC.headers.get("User-Agent")
    assert sent, (
        "the ir_tesla spec declares no User-Agent, so the fetcher sends "
        "whatever DEFAULT_USER_AGENT is -- which once was a 403 here")
    assert sent == IR_TESLA_USER_AGENT
    assert sent == BOT_USER_AGENT
    assert _on_the_wire(wire, SPEC).headers["User-Agent"] == IR_TESLA_USER_AGENT

    sentinel = dataclasses.replace(SPEC, headers={"User-Agent": "sentinel/ir_tesla"})
    assert _on_the_wire(wire, sentinel).headers["User-Agent"] == "sentinel/ir_tesla"


def test_the_user_agent_names_no_code_host():
    """The measured rule, stated as the thing that must stay true."""
    for agent in (IR_TESLA_USER_AGENT, DEFAULT_USER_AGENT):
        lowered = agent.lower()
        for blocked in BLOCKED_SUBSTRINGS:
            assert blocked not in lowered, (
                f"the user agent {agent!r} contains {blocked!r}, which "
                f"ir.tesla.com's edge answers with 403")


def test_the_user_agent_still_declares_what_this_is_and_no_one_else():
    """A working request is not the only requirement; an honest one is.

    The product name stays, so the host can see what is asking. The contact
    address does not: CLAUDE.md forbids a personal identifier in any outbound
    request. And an agent that imitates a particular browser build would be a
    disguise rather than a workaround.

    The policy, stated once: the neutral agent
    (``Mozilla/5.0 (compatible; research-check)``) names no person and no site
    and claims no browser build, so it is not a disguise. A disguise is a
    string that borrows a real browser's identity -- an engine, an operating
    system, a version. The default agent here is the project's own and carries
    no browser token at all; the neutral one is allowed only in the exact form
    the shared constant defines.
    """
    assert "TSLA-PaperBot" in IR_TESLA_USER_AGENT, "the product name is gone"
    assert "@" not in IR_TESLA_USER_AGENT, "a contact address is back"
    browser_identity = ("mozilla", "applewebkit", "gecko", "chrome", "safari",
                        "firefox", "edg/", "macintosh", "windows nt", "x11",
                        "iphone", "android")
    for agent in (IR_TESLA_USER_AGENT, DEFAULT_USER_AGENT):
        lowered = agent.lower()
        for token in browser_identity:
            assert token not in lowered, (
                f"{agent!r} imitates a browser ({token!r}), which is a disguise "
                f"and not a workaround")
    # The one Mozilla-shaped string allowed is the neutral one, unchanged: it
    # names no one and imitates no build.
    assert BROWSER_COMPATIBLE_USER_AGENT == "Mozilla/5.0 (compatible; research-check)"
    neutral = BROWSER_COMPATIBLE_USER_AGENT.lower()
    for token in browser_identity[1:]:
        assert token not in neutral, f"the neutral agent imitates a browser ({token!r})"


def test_the_override_is_this_spec_only(wire):
    """One host's edge rule must not change what sixteen publishers are told.

    The default is the identity-free project-name agent. A host that needs
    something else gets it on its own spec: the only agent that differs from
    the default is bing_news's browser-compatible one (it answers the default
    with an HTML page). ir_tesla and sec_edgar state the default explicitly.

    Asserted on what is sent, for every source, not on what the specs declare:
    a spec whose exception does not reach the transport is no exception, and a
    default that leaked into the specs' neighbours would show here.
    """
    assert DEFAULT_USER_AGENT == BOT_USER_AGENT
    overriding = [s.name for s in NEWS_SOURCES if s.headers.get("User-Agent")]
    assert sorted(overriding) == ["bing_news", "ir_tesla", "sec_edgar"]

    sent = {s.name: _on_the_wire(wire, s).headers["User-Agent"] for s in NEWS_SOURCES}
    assert sent["bing_news"] == BROWSER_COMPATIBLE_USER_AGENT
    differing = sorted(n for n, agent in sent.items() if agent != DEFAULT_USER_AGENT)
    assert differing == ["bing_news"], differing


@pytest.mark.network
def test_the_live_feed_answers_this_user_agent_and_refuses_one_naming_a_code_host():
    """The only proof that matters. Run with ``--network``."""
    import httpx

    url = SPEC.url
    ours = httpx.get(url, headers={"User-Agent": IR_TESLA_USER_AGENT},
                     timeout=20.0, follow_redirects=False)
    assert ours.status_code == 200, (
        f"{IR_TESLA_USER_AGENT!r} is no longer accepted: {ours.status_code}")

    releases = parse_ir_tesla(ours.content)
    assert releases, "the live body carried no /press-release/ items"
    for item in releases:
        assert item.published_ts is not None and item.published_ts.tzinfo
        assert item.origin == "ir.tesla.com"

    # A generic owner/repo, never a real one: no identity goes out, even here.
    naming_a_code_host = f"{BOT_USER_AGENT[:-1]}; +https://github.com/x/y)"
    blocked = httpx.get(url, headers={"User-Agent": naming_a_code_host},
                        timeout=20.0, follow_redirects=False)
    if blocked.status_code == 200:
        pytest.skip("ir.tesla.com now accepts an agent naming github.com; "
                    "the rule is no longer load-bearing")
    assert blocked.status_code == 403
