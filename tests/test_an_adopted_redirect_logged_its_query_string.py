"""D7 (gap hunt G5 review, 21 Nov 2026): the log line written when a permanent redirect is
adopted named the whole target, query string included.

The live case is the one that made DATA-6: ``https://www.fool.com/feeds/index.aspx`` answers 301
to ``https://www.fool.com/a/feeds/foolwatch?apikey=foolwatch-feed``. The INFO line
``fetch: <asked> moved permanently to <target> ...`` wrote that key into the log at every
adoption (once a run per feed), and the 403 hold line wrote the asked URL the same way. A query
string is where a feed puts a key. A log line names the host and the path; the query, any
user-info and any fragment are left out.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging

import httpx
import pytest
import respx

from tbot.data import fetch as fetch_module
from tbot.data.fetch import Fetcher
from tbot.data.sources import NEWS_SOURCES
from tbot.ops.health import SourceRegistry

T0 = dt.datetime(2026, 11, 20, 14, 0, tzinfo=dt.UTC)
RSS = (b'<?xml version="1.0"?><rss version="2.0"><channel><item><title>Tesla</title>'
       b"<pubDate>Fri, 20 Nov 2026 13:45:00 GMT</pubDate><link>https://example.com/a</link>"
       b"<guid>a1</guid></item></channel></rss>")

ASKED = "https://www.fool.com/feeds/index.aspx"
TARGET = "https://www.fool.com/a/feeds/foolwatch?apikey=foolwatch-feed"
SECRET = "foolwatch-feed"


@pytest.fixture()
def fetcher():
    registry = SourceRegistry()
    for spec in NEWS_SOURCES:
        registry.register(spec.name, critical=spec.critical,
                          expected_gap_s=spec.expected_gap_s, sparse=spec.sparse)
    f = Fetcher(registry=registry, max_retries=0)
    yield f
    f.close()


def _messages(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == fetch_module.log.name]


@respx.mock
def test_an_adopted_redirect_logged_its_query_string(fetcher, caplog):
    respx.get(ASKED).mock(return_value=httpx.Response(301, headers={"Location": TARGET}))
    respx.get(TARGET).mock(return_value=httpx.Response(200, content=RSS))
    with caplog.at_level(logging.INFO, logger=fetch_module.log.name):
        result = fetcher.get(ASKED, source="motley_fool", now=T0)
    assert result.ok
    adopted = [m for m in _messages(caplog) if "moved permanently" in m]
    assert len(adopted) == 1, "the adoption is still logged, once"
    assert SECRET not in adopted[0] and "apikey" not in adopted[0], adopted[0]
    # What stays: the host and the path, so the line still says where the feed went.
    assert "https://www.fool.com/a/feeds/foolwatch" in adopted[0]
    assert ASKED in adopted[0]
    # The behaviour is unchanged: the full target is still what is asked.
    assert fetcher._adopted[ASKED] == TARGET


@respx.mock
def test_a_403_hold_logged_the_query_string_of_the_url_it_held(fetcher, caplog):
    url = "https://feeds.example.test/rss?token=s3cret-token#frag"
    respx.get(url.split("#")[0]).mock(return_value=httpx.Response(403))
    with caplog.at_level(logging.INFO, logger=fetch_module.log.name):
        fetcher.get(url, source="globenewswire", now=T0)
    held = [m for m in _messages(caplog) if "answered 403" in m]
    assert len(held) == 1
    assert "s3cret-token" not in held[0] and "token=" not in held[0], held[0]
    assert "https://feeds.example.test/rss" in held[0]


@pytest.mark.parametrize("url, expected", [
    ("https://h.test/a/b?k=v", "https://h.test/a/b"),
    ("https://user:pw@h.test:8443/a?k=v#f", "https://h.test:8443/a"),
    ("https://h.test", "https://h.test"),
    ("https://[::1/a?k=v", "<unreadable url>"),
])
def test_the_loggable_form_of_a_url_names_host_and_path_only(url, expected):
    assert fetch_module._loggable_url(url) == expected


# ================================================================= review S3: httpx's own log line
def _every_record_text(caplog) -> list[tuple[str, int, str]]:
    return [(r.name, r.levelno, r.getMessage() + (r.exc_text or "")) for r in caplog.records]


@respx.mock
def test_httpx_logged_the_query_string_of_every_request(fetcher, caplog):
    """Review S3 of the W2-SCHEMA branch. D7 stopped the bot's own two lines, but httpx logs every
    request it makes at INFO, on its own logger, with the whole URL: ``HTTP Request: GET
    https://www.fool.com/a/feeds/foolwatch?apikey=foolwatch-feed "HTTP/1.1 200 OK"``, on every poll of
    that feed, and the test above reads only ``tbot.data.fetch``. One real ``Fetcher.get`` through httpx
    (the 301, then the adopted target, then a plain query URL), every logger at DEBUG: no record at any
    level or from any logger carries the query string.

    The line itself must stay: ``scripts/check_webull_bars_session.py`` reads ``HTTP Request:`` lines
    (host and path, and the status) to count requests to the old bar sources and 429s, and
    ``test_llm_gate_secrets.py::test_the_model_gate_silenced_the_bots_request_log`` pins that the bot
    keeps them. So the fix removes the query and keeps the line (setting the logger to WARNING would blind
    both)."""
    plain = "https://feeds.example.test/rss?token=s3cret-token"
    respx.get(ASKED).mock(return_value=httpx.Response(301, headers={"Location": TARGET}))
    respx.get(TARGET).mock(return_value=httpx.Response(200, content=RSS))
    respx.get(plain.split("?")[0]).mock(return_value=httpx.Response(200, content=RSS))
    with caplog.at_level(logging.DEBUG):
        caplog.set_level(logging.DEBUG, logger="httpx")
        assert fetcher.get(ASKED, source="motley_fool", now=T0).ok
        assert fetcher.get(plain, source="globenewswire", now=T0).ok
    records = _every_record_text(caplog)
    httpx_lines = [t for name, _lv, t in records if name == "httpx"]
    assert httpx_lines, "the test saw no httpx record: it cannot show the leak is closed"
    for name, level, text in records:
        assert SECRET not in text and "apikey" not in text, (name, level, text)
        assert "s3cret-token" not in text and "token=" not in text, (name, level, text)
    # the line is kept, with the host, the path and the status the check script reads
    assert any("HTTP Request: GET https://www.fool.com/a/feeds/foolwatch " in t and "200 OK" in t
               for t in httpx_lines), httpx_lines
    assert any("301 Moved Permanently" in t and ASKED in t for t in httpx_lines), httpx_lines


def test_the_request_line_still_matches_the_session_checks_pattern(caplog):
    """The check script's own pattern, imported from it (never typed here), still matches the line
    httpx writes once the query is gone."""
    import importlib.util
    import pathlib

    path = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "check_webull_bars_session.py"
    spec = importlib.util.spec_from_file_location("check_webull_bars_session_s3", path)
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    with respx.mock:
        respx.get("https://query1.finance.yahoo.com/v8/finance/chart/TSLA").mock(
            return_value=httpx.Response(200, content=b"{}"))
        with caplog.at_level(logging.INFO, logger="httpx"), httpx.Client() as client:
            client.get("https://query1.finance.yahoo.com/v8/finance/chart/TSLA?interval=5m&key=k1")
    [line] = [r.getMessage() for r in caplog.records if r.name == "httpx"]
    found = module._HTTP.match(line)
    assert found is not None and "key=k1" not in line
    assert module._YAHOO_BARS.search(found.group(2)), "the old-source check reads host and path only"


def test_the_redaction_is_installed_once_however_often_it_is_asked():
    """Installing twice leaves one filter per logger. (An earlier version of this test reloaded the module
    in this process: that REPLACED ``Fetcher`` with a second class, and ``offline_world`` -- which patches
    the new class while the application holds the old one -- stopped working for every test after it: a
    test of the quote overlay then dialled 17 real news hosts. The reload is done in a subprocess below.)"""
    for name in fetch_module._REDACTED_LOGGERS:
        fetch_module._redact_httpx_queries()
        marked = [f for f in logging.getLogger(name).filters if getattr(f, "tbot_redacts_queries", False)]
        assert len(marked) == 1, (name, len(marked))


def test_a_reload_of_the_fetch_module_stacked_a_second_filter():
    import subprocess
    import sys

    code = (
        "import importlib, logging\n"
        "import tbot.data.fetch as f\n"
        "importlib.reload(f)\n"
        "importlib.reload(f)\n"
        "print(sorted((n, sum(1 for x in logging.getLogger(n).filters\n"
        "                     if getattr(x, 'tbot_redacts_queries', False))) for n in f._REDACTED_LOGGERS))\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=180,
                          check=False)
    counts = ast.literal_eval(done.stdout.strip().splitlines()[-1])     # a list of (name, count) pairs
    assert counts and all(count == 1 for _name, count in counts), (done.stdout, done.stderr)


@pytest.mark.parametrize("text, expected", [
    ('HTTP Request: GET https://h.test/a?k=v "HTTP/1.1 200 OK"',
     'HTTP Request: GET https://h.test/a "HTTP/1.1 200 OK"'),
    ("no url here, a question? yes", "no url here, a question? yes"),
    ("two https://a.test/x?k=1 and https://b.test/y?k=2", "two https://a.test/x and https://b.test/y"),
    ("a plain https://h.test/a/b needs no change", "a plain https://h.test/a/b needs no change"),
])
def test_the_filter_drops_a_query_and_nothing_else(text, expected):
    record = logging.LogRecord("httpx", logging.INFO, __file__, 1, text, None, None)
    assert fetch_module._RedactQueryFilter().filter(record) is True
    assert record.getMessage() == expected


# verifier note 4 (W2-SCHEMA): the httpx filter used its own regex and cut the QUERY only. It now runs each URL
# through ``_loggable_url``, the bot's own sanitiser, so user-info, a ";key=value" path parameter and a
# fragment go too. One test per form, each through a real logger.
FORMS = {
    "a query string": ("https://h.test/a/b?apikey=SECRETQ&x=1", "https://h.test/a/b", "SECRETQ"),
    "user-info": ("https://user:SECRETU@h.test:8443/a/b", "https://h.test:8443/a/b", "SECRETU"),
    "a ;key=value path parameter": ("https://h.test/a;jsessionid=SECRETP/b", "https://h.test/a", "SECRETP"),
    "a fragment": ("https://h.test/a/b#SECRETF", "https://h.test/a/b", "SECRETF"),
    "all of them together": ("https://u:SECRETU@h.test/a;k=SECRETP?q=SECRETQ#SECRETF", "https://h.test/a",
                             "SECRET"),
}

# every logger the installed httpx and httpcore emit on (read from their source below, so a new child
# logger in a library upgrade turns the coverage test red)
LOGGERS = ("httpx", "httpcore", "httpcore.http11", "httpcore.http2", "httpcore.connection",
           "httpcore.proxy", "httpcore.socks")


@pytest.mark.parametrize("name", LOGGERS)
@pytest.mark.parametrize("form", list(FORMS))
def test_a_url_form_the_httpx_filter_left_in_the_log(caplog, name, form):
    url, expected, secret = FORMS[form]
    logger = logging.getLogger(name)
    with caplog.at_level(logging.DEBUG, logger=name):
        logger.info('HTTP Request: GET %s "HTTP/1.1 200 OK"', url)
        logger.debug("send_request_headers.started request=<Request [b'GET']> url=%s", url)
    texts = [r.getMessage() for r in caplog.records if r.name == name]
    assert len(texts) == 2
    for text in texts:
        assert secret not in text, (name, form, text)
        assert expected in text, (name, form, text)


def test_the_filter_and_the_bots_own_lines_use_one_sanitiser():
    """The same URL, the same words, whichever path writes the line."""
    for url, expected, _secret in FORMS.values():
        record = logging.LogRecord("httpx", logging.INFO, __file__, 1, "GET %s done", (url,), None)
        fetch_module._RedactQueryFilter().filter(record)
        assert record.getMessage() == f"GET {fetch_module._loggable_url(url)} done" == f"GET {expected} done"


def test_a_logger_httpx_or_httpcore_emits_on_has_no_redaction():
    """Every ``logging.getLogger("httpx...")`` or ``("httpcore...")`` in the installed libraries carries the
    filter. A child logger added by an upgrade fails here, not in the log."""
    import pathlib
    import re

    import httpcore
    import httpx

    found: set[str] = set()
    for package in (httpx, httpcore):
        for path in pathlib.Path(package.__file__).parent.rglob("*.py"):
            found.update(re.findall(r'getLogger\(\s*["\'](http(?:x|core)[\w.]*)["\']', path.read_text()))
    assert {"httpx", "httpcore.http11", "httpcore.connection"} <= found, found
    for name in sorted(found):
        marked = [f for f in logging.getLogger(name).filters if getattr(f, "tbot_redacts_queries", False)]
        assert marked, f"the logger {name!r} emits in the installed libraries and has no URL redaction"
        assert name in LOGGERS, f"{name!r} is not in this test's LOGGERS list: add it"


def test_a_path_parameter_was_logged():
    """``urlsplit().path`` keeps ``;key=value`` path parameters, which is where a token can ride too."""
    assert fetch_module._loggable_url("https://h.test/a;jsessionid=abc/b?k=v") == "https://h.test/a"
