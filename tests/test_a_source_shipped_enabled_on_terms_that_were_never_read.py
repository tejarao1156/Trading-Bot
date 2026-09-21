"""robots.txt was checked. The terms were never read. Only one of those is done.

`ir_tesla` shipped **enabled**, tier one, R=1.00 and exempt from the relevance
filter, on the strength of a clean ``robots.txt``. That half was real and is
re-checkable: ``https://ir.tesla.com/robots.txt`` answers 200 with 2,129 bytes
of stock Drupal, ``/rss.xml`` is not among the disallowed paths and there is no
``Crawl-delay`` (re-verified 2026-09-21).

The other half was never done, and the report that shipped the source quoted
verbatim terms clauses for Truth Social, GDELT and SEC and quoted none for the
one source it actually built. Every route to Tesla's terms was tried on
2026-09-21 and every one failed::

    https://www.tesla.com/about/legal   403  Akamai, three user agents
    https://www.tesla.com/robots.txt    403  Akamai -- the file itself
    https://ir.tesla.com/               403  Akamai
    https://ir.tesla.com/terms-of-use   404
    https://ir.tesla.com/legal          404
    https://ir.tesla.com/privacy        404
    archived copy of /legal/terms            a bot challenge, not the terms

``https://www.tesla.com/about/legal`` is not a guess: it is the only legal link
in ir.tesla.com's own page chrome.

So nobody has read what this feed is served under. **That is not a prohibition
and it is not permission**, and the repo rule says which way an unknown falls:
a source that is not clearly permitted is disabled by default with the reason
stated in code, and the operator -- who can open a browser and read the page
this bot cannot -- decides.

**What this file does NOT claim.** The 403 that forced `IR_TESLA_USER_AGENT` is
not evidence of an anti-automation policy, and this test must not be read as
saying it is. Measured on ``/rss.xml`` 2026-09-21, ``curl/8.7.1`` and
``python-requests/2.32.3`` are both answered 200 with the whole feed, while any
user agent naming github.com, gitlab.com or google.com is answered 403 --
Googlebot's own published string included. An edge that meant to stop
automation would stop ``curl`` first. The switch here is about the unread
terms and nothing else.
"""
import os
import pathlib
import subprocess
import sys

import pytest

from tbot.data.sources import NEWS_SOURCES, _ir_tesla_allowed

SPEC = next(s for s in NEWS_SOURCES if s.name == "ir_tesla")

_PROBE = (
    "from tbot.data.news import TIER1, ir_tesla_allowed\n"
    "from tbot.data.sources import NEWS_SOURCES\n"
    "spec = next(s for s in NEWS_SOURCES if s.name == 'ir_tesla')\n"
    "print(ir_tesla_allowed(), 'ir_tesla' in TIER1, spec.enabled)\n"
)


def _in_fresh_process(env: str | None) -> list[str]:
    """``[switch, tier-one grant, spec.enabled]`` as a new process sees them.

    All three are read at import, so the only honest way to ask what the
    *default* is, is to ask a process that was started with the default --
    an operator who has set ``TBOT_ALLOW_IR_TESLA`` in their own shell must
    not turn this suite red, and must not be able to hide a regression either.
    """
    import tbot

    child = dict(os.environ)
    child.pop("TBOT_ALLOW_IR_TESLA", None)
    if env is not None:
        child["TBOT_ALLOW_IR_TESLA"] = env
    # Point the child at the same `tbot` this process imported. Without it a
    # checkout under test would silently be proved against an installed copy.
    child["PYTHONPATH"] = os.pathsep.join(
        [str(pathlib.Path(tbot.__file__).parent.parent),
         child.get("PYTHONPATH", "")]).rstrip(os.pathsep)

    out = subprocess.run([sys.executable, "-c", _PROBE], check=True,
                         capture_output=True, text=True, env=child).stdout
    return out.split()

# Every route tried for Tesla's terms, and what it answered on 2026-09-21.
TERMS_ROUTES = {
    "https://www.tesla.com/about/legal": 403,
    "https://www.tesla.com/robots.txt": 403,
    "https://ir.tesla.com/": 403,
    "https://ir.tesla.com/terms-of-use": 404,
    "https://ir.tesla.com/legal": 404,
    "https://ir.tesla.com/privacy": 404,
}


def test_a_source_shipped_enabled_on_terms_that_were_never_read():
    """The unread half decides the default, and the default is off."""
    assert _in_fresh_process(None) == ["False", "False", "False"], (
        "ir_tesla is enabled by default. Its robots.txt permits the path, but "
        "Tesla's terms could not be read from any of six routes, and an "
        "unknown ships off with the reason in the code -- not on by "
        "inheritance from a 200.")


def test_the_operator_can_turn_it_on_and_nothing_else_can(monkeypatch):
    """Off by default, on by one explicit environment variable."""
    monkeypatch.delenv("TBOT_ALLOW_IR_TESLA", raising=False)
    assert _ir_tesla_allowed() is False

    for truthy in ("1", "true", "TRUE", "Yes", " yes "):
        monkeypatch.setenv("TBOT_ALLOW_IR_TESLA", truthy)
        assert _ir_tesla_allowed() is True, truthy

    for falsy in ("", "0", "no", "maybe", "false"):
        monkeypatch.setenv("TBOT_ALLOW_IR_TESLA", falsy)
        assert _ir_tesla_allowed() is False, falsy


def test_the_reason_is_in_the_code_and_not_only_in_a_report():
    """A switch with no stated reason is a switch nobody can audit.

    The rule is "disabled by default **with the reason stated in code**". A
    reader who finds this source off must be able to see, without leaving the
    file, that robots.txt was clean and the terms were not readable.
    """
    note = SPEC.note or ""
    assert "TBOT_ALLOW_IR_TESLA" in note, "the note does not name the override"
    assert "robots.txt" in note, "the note does not say robots.txt was checked"
    assert "UNREAD" in note or "unread" in note, (
        "the note does not say the terms are unread, which is the whole "
        "reason this source ships off")
    assert "www.tesla.com/about/legal" in note, (
        "the note does not name the document that could not be read")

    doc = _ir_tesla_allowed.__doc__ or ""
    for route in TERMS_ROUTES:
        assert route.rstrip("/") in doc, (
            f"{route} is not recorded in `_ir_tesla_allowed`, so the next "
            f"reader cannot tell what was already tried")


def test_the_gate_is_read_at_import_and_the_operator_is_told_so():
    """`enabled` is a value, not a callable, so the switch is read once.

    This is a property of `SourceSpec`, and it is worth pinning because the
    failure it would cause is silent: exporting the variable after the process
    is up would look like it worked and change nothing.
    """
    assert isinstance(SPEC.enabled, bool)
    assert "_ir_tesla_allowed" in (SPEC.note or "")


def test_the_switch_moves_the_tier_one_grant_with_it():
    """Off must mean off in both places, or /api/blockers tells the operator
    a source that nothing polls could resolve their story.

    That is the `fred` defect exactly --
    ``test_a_tier_one_source_without_a_fetcher_is_an_advertisement`` is named
    after it -- and disabling a spec without dropping its tier-one grant would
    have reintroduced it under a different cause.
    """
    from tbot.data.news import TIER1

    assert ("ir_tesla" in TIER1) == SPEC.enabled == _ir_tesla_allowed()


@pytest.mark.parametrize(("env", "expected"),
                         [(None, False), ("", False), ("0", False),
                          ("true", True), ("1", True)])
def test_both_halves_follow_one_switch_in_a_fresh_process(env, expected):
    """`TIER1` and `enabled` are read at import, so prove it at import.

    Monkeypatching the environment inside this process proves nothing: both
    values were fixed when the modules loaded. A subprocess is the only honest
    way to show the switch does what the docstrings say in each direction.
    """
    assert _in_fresh_process(env) == [str(expected)] * 3, (
        f"TBOT_ALLOW_IR_TESLA={env!r}: the switch, the tier-one grant and the "
        f"spec must move together")


@pytest.mark.network
def test_robots_txt_still_permits_the_feed_path():
    """The half that WAS verified, kept re-verifiable. Run with ``--network``.

    If Tesla ever disallows ``/rss.xml`` this must fail even though the source
    is already off, because the note claims robots.txt is clean and that claim
    has to stay true or be withdrawn.
    """
    import httpx

    from tbot.data.sources import IR_TESLA_USER_AGENT

    r = httpx.get("https://ir.tesla.com/robots.txt",
                  headers={"User-Agent": IR_TESLA_USER_AGENT}, timeout=20.0)
    assert r.status_code == 200
    body = r.text

    group, disallowed = False, []
    for raw in body.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            group = value == "*"
        elif group and key == "disallow" and value:
            disallowed.append(value)
        elif group and key == "crawl-delay":
            pytest.fail(f"ir.tesla.com now declares Crawl-delay: {value}")

    assert disallowed, "no Disallow lines parsed; the file shape changed"
    for path in disallowed:
        assert not "/rss.xml".startswith(path.rstrip("*")), (
            f"/rss.xml is now covered by Disallow: {path}")


@pytest.mark.network
def test_the_terms_are_still_unreadable():
    """If Tesla ever serves its terms, this fails and the switch gets revisited.

    A test that says "still can't read it" is not decoration: the whole reason
    this source is off is a document nobody could open, and the day it opens is
    the day that reason expires.
    """
    import httpx

    from tbot.data.sources import IR_TESLA_USER_AGENT

    readable = []
    for url in TERMS_ROUTES:
        try:
            r = httpx.get(url, headers={"User-Agent": IR_TESLA_USER_AGENT},
                          timeout=20.0, follow_redirects=True)
        except httpx.HTTPError as exc:          # a network fault is not a finding
            pytest.skip(f"{url}: {exc}")
        if r.status_code == 200:
            readable.append(url)

    assert not readable, (
        f"these now answer 200: {readable}. Read the terms and either record "
        f"the verbatim clause and turn ir_tesla on, or record the prohibition "
        f"and delete the switch.")
