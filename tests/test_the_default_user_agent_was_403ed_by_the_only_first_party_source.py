"""Eight green tests, and the first live call was a 403.

`ir_tesla` is the only first-party source the terms leave open and the newest
tier-one member. Its spec, its parser and eight unit tests were all passing
when the first real request to ``https://ir.tesla.com/rss.xml`` came back
``HTTP 403`` from ``AkamaiGHost``.

The cause is `fetch.DEFAULT_USER_AGENT`::

    TSLA-PaperBot/0.1 (research; +https://github.com/tejarao1156/Trading-Bot)

Narrowed by substitution over eight strings on 2026-09-20. The rule is the
*domain* inside the string and nothing else about the format:

    ...(research; +https://github.com/tejarao1156/Trading-Bot)   403
    ...(research; +https://github.com/x/y)                       403
    ...(research; +https://gitlab.com/tejarao1156/Trading-Bot)   403
    ...(research; +https://example.com/tejarao1156/Trading-Bot)  200
    "github.com"                                                 403
    "TSLA-PaperBot/0.1"                                          200
    "TSLA-PaperBot research aiteam@wybe.ai"                      200

**The fix is not a disguise and this file exists to keep it from becoming
one.** The bot still declares a product name and a contact address, exactly as
it does for sec.gov. What was removed is a substring an edge rule rejects.
robots.txt permits the path and the 403 body is Akamai's generic "Access
Denied", with no mention of terms, crawling or permission.

What this would have cost if it had shipped unrun: the source is `sparse`, so
health is judged on request success -- the failures would have shown. But the
feed publishes about 20 items a year, so between quarters there is nothing to
notice missing, and the one moment it matters is the morning of a production
and deliveries release.

Run the code against live data before believing it works.
"""
import pytest

from tbot.data.fetch import DEFAULT_USER_AGENT
from tbot.data.sources import IR_TESLA_USER_AGENT, NEWS_SOURCES, parse_ir_tesla

SPEC = next(s for s in NEWS_SOURCES if s.name == "ir_tesla")

# Every domain measured to trigger the block.
BLOCKED_SUBSTRINGS = ("github.com", "gitlab.com")


def test_the_default_user_agent_was_403ed_by_the_only_first_party_source():
    """The spec must not fall back to the default, because the default is 403."""
    sent = SPEC.headers.get("User-Agent")
    assert sent, (
        "the ir_tesla spec declares no User-Agent, so the fetcher sends "
        "DEFAULT_USER_AGENT -- which ir.tesla.com answers with HTTP 403, and "
        "the only first-party tier-one source goes quiet")
    assert sent != DEFAULT_USER_AGENT
    assert sent == IR_TESLA_USER_AGENT


def test_the_user_agent_names_no_code_host():
    """The measured rule, stated as the thing that must stay true."""
    lowered = IR_TESLA_USER_AGENT.lower()
    for blocked in BLOCKED_SUBSTRINGS:
        assert blocked not in lowered, (
            f"the ir_tesla user agent contains {blocked!r}, which "
            f"ir.tesla.com's edge answers with 403")


def test_the_user_agent_still_declares_who_this_is():
    """A working request is not the only requirement; an honest one is.

    Dropping the URL must not turn into dropping the identity. Removing the
    contact address, or sending a browser string, would make this a disguise
    rather than a workaround, and sec.gov's fair-access policy asks for the
    same declaration in the other direction.
    """
    assert "TSLA-PaperBot" in IR_TESLA_USER_AGENT, "the product name is gone"
    assert "aiteam@wybe.ai" in IR_TESLA_USER_AGENT, "the contact is gone"
    assert "Mozilla" not in IR_TESLA_USER_AGENT, (
        "the user agent claims to be a browser, which is a disguise and not a "
        "workaround")


def test_the_override_is_this_spec_only():
    """One host's edge rule must not change what sixteen publishers are told.

    Editing `fetch.DEFAULT_USER_AGENT` would have fixed ir.tesla.com and
    silently changed the identity this bot presents everywhere else, including
    to sec.gov, which blocks *undeclared* tools.
    """
    assert "github.com" in DEFAULT_USER_AGENT, (
        "DEFAULT_USER_AGENT was edited to work around one host. Put the "
        "override on the spec that needs it.")
    overriding = [s.name for s in NEWS_SOURCES if s.headers.get("User-Agent")]
    assert sorted(overriding) == ["ir_tesla", "sec_edgar"]


@pytest.mark.network
def test_the_live_feed_answers_this_user_agent_and_not_the_default():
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

    blocked = httpx.get(url, headers={"User-Agent": DEFAULT_USER_AGENT},
                        timeout=20.0, follow_redirects=False)
    if blocked.status_code == 200:
        pytest.skip("ir.tesla.com now accepts DEFAULT_USER_AGENT; the "
                    "override is harmless but no longer load-bearing")
    assert blocked.status_code == 403
