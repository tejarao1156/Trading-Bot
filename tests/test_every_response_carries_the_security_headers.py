"""The dashboard answered with no response hardening at all.

``GET /api/status`` came back with ``date``, ``server``, ``content-length`` and
``content-type`` and nothing else: no ``Content-Security-Policy``, no
``X-Frame-Options``, no ``X-Content-Type-Options``, no ``Referrer-Policy``. The
page is unauthenticated, sits behind a public quick tunnel (a recorded
operator decision) and fills 209 ``innerHTML`` sites, so one missed ``esc()``
would have run in the operator's browser with the whole API within its reach.

What the policy can be is decided by what the page is, and the page is one
inline ``<script>`` and one inline ``<style>`` with a single same-origin
``fetch``. So:

* ``script-src`` and ``style-src`` must allow ``'unsafe-inline'`` -- the page
  is its own script, and 253 elements carry ``style=""``. Nothing else.
* ``default-src 'none'`` withholds every other fetch: images, fonts, frames,
  workers, media. ``connect-src 'self'`` is what stops an injected script
  posting the data elsewhere.
* ``frame-ancestors 'none'`` with ``X-Frame-Options: DENY``; ``form-action``
  and ``base-uri`` ``'none'`` (the page has no form and no ``<base>``).
* No Host allow-list: the quick tunnel's hostname changes on every start and
  cloudflared forwards it, so a list would turn the dashboard dark.
* The generated ``/api/docs`` page loads Swagger UI from a CDN, so it gets the
  framing and form directives only.

A real browser was not available to the author. ``test_the_page_needs_nothing
_the_policy_withholds`` is the substitute: it reads the page and fails if it
starts to need something the policy refuses, which is a dashboard that goes
silently blank, never a build that tells anyone.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tbot.web.api import DashboardState, create_app

PAGE = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" /
        "static" / "index.html")

ALLOWED_SOURCES = {"'none'", "'self'", "'unsafe-inline'"}
"""Every source keyword the page policy may contain. No wildcard, no scheme, no
host, no ``'unsafe-eval'``: widening this is a decision, and it fails here."""


def _directives(csp: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in csp.split(";"):
        words = part.split()
        if words:
            out[words[0]] = words[1:]
    return out


@pytest.fixture()
def app():
    return create_app(DashboardState(config={"symbol": "TSLA", "capital": 1000.0}))


@pytest.fixture()
def client(app):
    return TestClient(app, raise_server_exceptions=False)


def _assert_simple_headers(response, where: str) -> None:
    h = response.headers
    assert h.get("x-content-type-options") == "nosniff", where
    assert h.get("x-frame-options") == "DENY", where
    assert h.get("referrer-policy") == "no-referrer", where
    csp = _directives(h.get("content-security-policy", ""))
    assert csp.get("frame-ancestors") == ["'none'"], (where, csp)
    assert csp.get("base-uri") == ["'none'"], (where, csp)
    assert csp.get("form-action") == ["'none'"], (where, csp)


# --------------------------------------------------------------------- headers
def test_every_response_carries_the_security_headers(app, client):
    """The index, every API route, a 404, a 422, a 405 and the static mount."""
    paths = {"/", "/static/index.html", "/openapi.json", "/api/no-such-route"}
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", set()) or set()
        if "GET" in methods and path.startswith("/api/") and "{" not in path:
            paths.add(path)
    assert len(paths) > 30, "the route walk found almost nothing"

    for path in sorted(paths):
        response = client.get(path)
        _assert_simple_headers(response, f"GET {path} -> {response.status_code}")
        if path != "/api/docs":
            policy = _directives(response.headers["content-security-policy"])
            assert policy.get("default-src") == ["'none'"], path

    refused = client.get("/api/news", params={"max_age_h": "inf"})
    assert refused.status_code == 422
    _assert_simple_headers(refused, "a 422")
    wrong_method = client.post("/api/status")
    assert wrong_method.status_code == 405
    _assert_simple_headers(wrong_method, "a 405")


def test_an_unhandled_error_response_carries_the_security_headers_too(app):
    """A 500 is a response. It is produced outside the user middleware stack."""
    def boom():
        raise RuntimeError("synthetic failure inside a handler")

    app.add_api_route("/api/_boom", boom, methods=["GET"])
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/api/_boom")
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    _assert_simple_headers(response, "a 500")


def test_the_page_policy_allows_only_what_the_page_is(client):
    page = client.get("/")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    policy = _directives(page.headers["content-security-policy"])

    assert policy["default-src"] == ["'none'"]
    assert policy["script-src"] == ["'unsafe-inline'"]
    assert policy["style-src"] == ["'unsafe-inline'"]
    assert policy["connect-src"] == ["'self'"]
    for directive, sources in policy.items():
        assert set(sources) <= ALLOWED_SOURCES, (directive, sources)
    for forbidden in ("*", "http:", "https:", "data:", "blob:", "'unsafe-eval'"):
        assert forbidden not in page.headers["content-security-policy"], forbidden


def test_the_generated_docs_page_is_not_given_a_policy_that_blanks_it(client):
    """Swagger UI is loaded from a CDN by FastAPI's own HTML; a script-src of
    'unsafe-inline' alone would leave a blank page. It gets the framing and
    form directives, and no fetch directives."""
    docs = client.get("/api/docs")
    assert docs.status_code == 200
    _assert_simple_headers(docs, "/api/docs")
    policy = _directives(docs.headers["content-security-policy"])
    assert not {"default-src", "script-src", "style-src", "connect-src"} & set(policy)


def test_a_header_a_handler_set_itself_is_not_overwritten():
    from fastapi.responses import JSONResponse

    app = create_app(DashboardState(config={"symbol": "TSLA", "capital": 1000.0}))

    def custom():
        return JSONResponse({"ok": True}, headers={"Referrer-Policy": "same-origin"})

    app.add_api_route("/api/_custom", custom, methods=["GET"])
    response = TestClient(app).get("/api/_custom")
    assert response.headers["referrer-policy"] == "same-origin"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_no_host_allow_list_was_added(client):
    """The quick tunnel's hostname changes on every start and cloudflared
    forwards it; refusing an unknown Host would turn the dashboard dark."""
    for host in ("127.0.0.1:8787", "localhost", "quiet-wombat-1234.trycloudflare.com",
                 "dashboard.example.test"):
        assert client.get("/api/status", headers={"Host": host}).status_code == 200, host


# ------------------------------------------------------------ the page's needs
_FETCHING_CSS = re.compile(r"url\(\s*[\"']?(?!#)|@import|@font-face|image-set\(", re.I)
"""CSS that asks the browser to fetch something. ``url(#id)`` is a reference
into the same document (an SVG gradient or filter) and is not a fetch."""


class _Markup(HTMLParser):
    """Collects what the static markup (comments excluded) asks the browser to
    fetch or run, and the inline script and style text."""

    FETCHING_TAGS = frozenset({"link", "img", "iframe", "frame", "object", "embed",
                               "form", "base", "audio", "video", "source", "track"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.problems: list[str] = []
        self.script = ""
        self.style = ""
        self._open = ""

    def handle_starttag(self, tag, attrs):
        self._open = tag
        if tag in self.FETCHING_TAGS:
            self.problems.append(f"<{tag}> in the markup")
        for name, value in attrs:
            if name.startswith("on"):
                self.problems.append(f"inline handler {name} on <{tag}>")
            if name in {"src", "action", "formaction", "poster", "srcset", "data"}:
                self.problems.append(f"<{tag} {name}=...>")
            if name in {"href", "xlink:href"} and value and not value.startswith("#"):
                self.problems.append(f"<{tag} {name}={value!r}> leaves the document")
            if name == "style" and value and _FETCHING_CSS.search(value):
                self.problems.append(f"<{tag} style=...> fetches something")
            if value and value.strip().lower().startswith("javascript:"):
                self.problems.append(f"javascript: URL on <{tag} {name}>")

    def handle_endtag(self, tag):
        self._open = ""

    def handle_data(self, data):
        if self._open == "script":
            self.script += data
        elif self._open == "style":
            self.style += data


def page_needs(html: str) -> list[str]:
    """Everything in ``html`` that the page policy would refuse (empty: none).

    Reads: the static markup (tags, every attribute including ``style=""``), the
    inline ``<style>`` text, and the inline script's text for the shapes a
    fetch takes there (``fetch``, other transports, template-string elements,
    ``src=``, ``javascript:``, CSS ``url()`` / ``@import``).

    Does NOT cover: a URL assembled from pieces at run time (``"ht" + "tp:"``),
    an element built with ``createElement`` and given its address from data,
    or a ``<use href>`` / ``<image href>`` inside a template string. A browser
    would refuse those silently; ``scripts/verify_ui.py`` is what sees them.
    """
    markup = _Markup()
    markup.feed(html)
    problems = list(markup.problems)
    script, style = markup.script, markup.style

    if not script.strip():
        problems.append("no inline script found: the scan is looking at nothing")
    # D12 (25 Nov 2026): two fetch() calls are left, the plain GET and the Sell POST (it was four: Run Council Now
    # and the long_term Apply and Reject went with the model layer).
    if len(re.findall(r"\bfetch\(", script)) != 2:
        problems.append("the page no longer has exactly two fetch() calls")
    for what in ("XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon",
                 "new Worker", "new SharedWorker", "importScripts", "document.write",
                 "eval(", "new Function(", "import("):
        if what in script:
            problems.append(f"script uses {what}")
    for match in re.finditer(r"<(?:img|iframe|frame|object|embed|form|link|base|"
                             r"audio|video|source|track)\b", script):
        problems.append(f"script builds <{match.group(0)[1:]}>")
    if re.search(r"<[a-zA-Z][^<>]*\son[a-z]+\s*=\s*[\"'\\]", script):
        problems.append("script builds an element with an inline handler attribute")
    if re.search(r"\bsrc\s*=|javascript:", script):
        problems.append("script sets a src or a javascript: URL")
    for path in re.findall(r"(?<![.\w])get\(\s*[\"'`]([^\"'`]+)[\"'`]", script):
        if not path.startswith("/") or path.startswith("//"):
            problems.append(f"get({path!r}) is not a same-origin path")
    if _FETCHING_CSS.search(style):
        problems.append("the stylesheet fetches something")
    if _FETCHING_CSS.search(script):
        problems.append("script builds CSS that fetches something")
    return problems


def test_the_page_needs_nothing_the_policy_withholds():
    html = PAGE.read_text(encoding="utf-8")
    assert page_needs(html) == []


@pytest.mark.parametrize("addition, expected", [
    ('<img src="https://example.test/x.png">', "<img>"),
    ('<link rel="stylesheet" href="https://example.test/x.css">', "<link>"),
    ('<script src="https://example.test/x.js"></script>', "src"),
    ('<button onclick="x()">go</button>', "inline handler onclick"),
    ('<a href="https://example.test/">out</a>', "leaves the document"),
    ('<form action="/x"></form>', "<form>"),
    ('<script>fetch("https://example.test/leak");</script>', "exactly two fetch"),
    ('<script>new WebSocket("wss://example.test");</script>', "WebSocket"),
    ('<script>el.innerHTML=`<img src="x" onerror="y()">`;</script>', "builds <img"),
    ('<script>el.innerHTML=`<span onclick="y()">`;</script>', "inline handler attribute"),
    ('<style>body{background:url(https://example.test/b.png)}</style>', "stylesheet fetches"),
    # A style ATTRIBUTE is CSS too: 253 elements carry one today, and none may fetch.
    ('<div style="background:url(https://example.test/x.png)">x</div>',
     "<div style=...> fetches"),
    ("<div style=\"background-image:url('https://example.test/x.png')\">x</div>",
     "<div style=...> fetches"),
    ('<div style="background:image-set(\'a.png\' 1x)">x</div>', "<div style=...> fetches"),
    ('<script>el.innerHTML=`<div style="background:url(https://example.test/x.png)">`;'
     '</script>', "script builds CSS that fetches"),
    ('<script>el.style.backgroundImage="url(https://example.test/x.png)";</script>',
     "script builds CSS that fetches"),
    ('<svg><image xlink:href="https://example.test/x.png"/></svg>', "leaves the document"),
])
def test_the_scan_notices_a_page_that_starts_needing_something_withheld(
        addition, expected):
    """The scan is only a substitute for a browser if it can fail."""
    html = PAGE.read_text(encoding="utf-8").replace("</body>", addition + "</body>")
    found = page_needs(html)
    assert any(expected in problem for problem in found), (expected, found)


@pytest.mark.parametrize("addition", [
    '<svg><defs><linearGradient id="g"/></defs><rect fill="url(#g)"/></svg>',
    '<div style="fill:url(#g);color:red">x</div>',
    '<script>el.innerHTML=`<rect fill="url(#g)"/>`;</script>',
    '<a href="#home">home</a>',
])
def test_the_scan_does_not_flag_a_reference_into_the_same_document(addition):
    """The scan must not cry wolf at ``url(#id)``: a chart that fills with an SVG
    gradient is not a fetch, and a test that fails on it would be switched off."""
    html = PAGE.read_text(encoding="utf-8").replace("</body>", addition + "</body>")
    assert page_needs(html) == []
