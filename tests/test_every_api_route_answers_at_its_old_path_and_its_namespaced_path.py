"""Every /api route answers at its old path AND at its namespaced path (segregation H).

The plan (``docs/SEGREGATION-PLAN-2026-11-11.md``, item 8) splits the API the way the
code is split: ``/api/paper_trading/...``, ``/api/shadow_learning/...`` and
``/api/data/...``. The change is additive. The old path stays live, because scripts
(``scripts/why_no_order.sh``, ``scripts/ten_seconds.sh``) and other tools still read
it, and the new path must be the SAME handler, not a copy that can drift.

What each test guards:

* a served route nobody classified (a new route added without a bucket);
* a route moved to a different bucket without anyone deciding it (the buckets are
  pinned here by name, so a reclassification is a visible diff);
* an alias that is missing, answers 404, or runs a different handler;
* the two paths answering differently for the same request;
* the page still reading an old path, reading a namespaced path the API does not
  serve, or keeping a ``readFail`` lookup under a path it no longer fetches (the
  header's "why" for a failed read would then go blank, silently).
"""
from __future__ import annotations

import datetime as dt
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.ops.health import SourceRegistry
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app
from tbot.web.api_namespace import (
    API_NAMESPACE,
    BUCKETS,
    DATA,
    PAPER_TRADING,
    SHADOW_LEARNING,
    namespaced_path,
)
from tests.page_harness import legacy_path
from tests.test_dashboard_render import READS_STOPPED_ON_PURPOSE, fetched_paths, script_code

#: Pinned by name. Changing a route's bucket must change this file too.
PAPER = {"/api/long_term", "/api/strategy_boxes", "/api/tsla_chart"}      # 7 Dec 2026: the Tesla chart is the F2 gate's own display, so its route is paper trading's (part P2)
# 5 Dec 2026 (removal of every strategy but long_term, group G1): the shadow bucket is empty; its routes were removed and
# /api/strategy_boxes (rewritten for long_term) moved to the paper bucket.
SHADOW: set[str] = set()

#: The query strings the page itself sends (index.html's refresh()).
PAGE_QUERIES = {
    "/api/potential": "?limit=400",
    "/api/trades": "?limit=200",
    "/api/cycles": "?limit=30",
    "/api/all_trades": "?days=5",
}

#: FastAPI's own routes and the page itself: not data routes, never namespaced.
NOT_NAMESPACED = {"/", "/openapi.json", "/api/docs", "/docs/oauth2-redirect", "/redoc",
                  "/static"}

#: LLM-CONSOLE Feature 7b (14 Nov 2026) (D12, 25 Nov 2026: the Apply, Reject and Run Council Now routes went
#: with the model layer, so only the Sell route is left): this
#: dashboard's POST route, user-triggered actions rather than data the page reads on load --
#: never part of the GET-based old-path/namespaced-path aliasing this whole file guards
#: (`_old_paths` already excludes non-GET routes for the same reason). Pinned by its own
#: fetched prefix (the longest literal text `fetched_paths()` can ever capture from a dynamic
#: template-literal URL, or the exact static path when the route has no dynamic segment), the
#: same "pinned by name" convention every other set in this file already uses.
ACTION_ROUTE_PREFIXES = {"/api/manual_close/"}

NAMESPACED = re.compile(r"^/api/(?:" + "|".join(BUCKETS) + r")/")


@pytest.fixture()
def app(snapshot, tmp_path):
    reg = SourceRegistry()
    reg.register("yahoo_chain", critical=True, expected_gap_s=900)
    reg.get("yahoo_chain").record_success(dt.datetime.now(dt.UTC),
                                          content_ts=dt.datetime.now(dt.UTC))
    return create_app(DashboardState(
        config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), registry=reg, snapshot=snapshot))


def _api_routes(app) -> dict[str, APIRoute]:
    return {r.path: r for r in app.routes if isinstance(r, APIRoute)}


def _old_paths(app) -> set[str]:
    """Every un-namespaced data route this migration covers -- GET only, by design: the whole
    old-path/namespaced-path aliasing scheme this file guards is specifically about the data
    reads the page fetches on load, each readable identically at two paths
    (``test_every_namespaced_route_is_the_same_handler_as_its_old_path`` asserts
    ``methods == {"GET"}`` for every one of them). LLM-CONSOLE Feature 7 (14 Nov 2026) added
    this dashboard's first-ever POST routes -- user-triggered actions, never fetched on page
    load and never aliased at a second path -- so a non-GET route is excluded here rather
    than forced into a bucket that was never meant for it."""
    return {p for p, r in _api_routes(app).items()
            if p.startswith("/api/") and not NAMESPACED.match(p) and "GET" in r.methods}


# ------------------------------------------------------------------ classification
def test_every_served_route_has_exactly_one_bucket(app):
    old = _old_paths(app)
    assert len(old) >= 30, f"the route walk found almost nothing: {sorted(old)}"
    assert not old - set(API_NAMESPACE), (
        f"served but not classified in tbot.web.api_namespace: {sorted(old - set(API_NAMESPACE))}")
    assert not set(API_NAMESPACE) - old, (
        f"classified but not served: {sorted(set(API_NAMESPACE) - old)}")
    assert set(API_NAMESPACE.values()) <= set(BUCKETS)


def test_the_buckets_are_the_ones_the_plan_decided():
    paper = {p for p, b in API_NAMESPACE.items() if b == PAPER_TRADING}
    shadow = {p for p, b in API_NAMESPACE.items() if b == SHADOW_LEARNING}
    data = {p for p, b in API_NAMESPACE.items() if b == DATA}
    assert paper == PAPER, "paper trading is long_term only"
    assert shadow == SHADOW
    # The ledger, the cross-strategy summaries and the switches stay common.
    for path in ("/api/positions", "/api/trades", "/api/pnl", "/api/money_confidence",
                 "/api/potential", "/api/strategy_status", "/api/features",
                 "/api/confidence", "/api/switches"):
        assert path in data, path
    assert len(paper) + len(shadow) + len(data) == len(API_NAMESPACE)


def test_the_page_and_the_frameworks_own_routes_are_not_namespaced(app):
    paths = {getattr(r, "path", "") for r in app.routes}
    assert {"/", "/api/docs", "/openapi.json", "/static"} <= paths
    for path in NOT_NAMESPACED:
        assert path not in API_NAMESPACE, path
    for bucket in BUCKETS:
        assert f"/api/{bucket}/" not in paths and f"/api/{bucket}" not in paths
    page = TestClient(app).get("/")
    assert page.status_code == 200 and "<script" in page.text


def test_namespaced_and_legacy_path_are_inverse():
    for path in API_NAMESPACE:
        new = namespaced_path(path)
        assert new == f"/api/{API_NAMESPACE[path]}/{path.removeprefix('/api/')}"
        assert legacy_path(new) == path
        assert legacy_path(path) == path, "an old path maps to itself"
    assert legacy_path("/api/data/no_such_route") == "/api/data/no_such_route"


# ------------------------------------------------------------------ same handler
def test_every_namespaced_route_is_the_same_handler_as_its_old_path(app):
    routes = _api_routes(app)
    missing = [namespaced_path(p) for p in API_NAMESPACE if namespaced_path(p) not in routes]
    assert not missing, f"no namespaced route registered for: {missing}"
    for path in API_NAMESPACE:
        old, new = routes[path], routes[namespaced_path(path)]
        assert new.endpoint is old.endpoint, f"{new.path} runs a different handler"
        assert new.methods == old.methods == {"GET"}, (path, new.methods)
        assert new.response_model == old.response_model, path
        assert type(new.response_class) is type(old.response_class), path
        assert new.status_code == old.status_code, path
        assert new.name == old.name, path
        assert ([q.name for q in new.dependant.query_params]
                == [q.name for q in old.dependant.query_params]), path
    # One alias per old route, and nothing else under the three prefixes.
    under = {p for p in routes if NAMESPACED.match(p)}
    assert under == {namespaced_path(p) for p in API_NAMESPACE}


def _shape(value):
    """The structure of a JSON value: dict keys and value kinds, recursively."""
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    return type(value).__name__


@pytest.mark.parametrize("path", sorted(API_NAMESPACE))
def test_both_paths_answer_the_same(app, path):
    """Same status, and the same body wherever the endpoint is deterministic.

    The old path is read twice, around the new one. When those two agree the
    endpoint is deterministic for this state, and the new path must match it
    exactly; when they differ (a clock in the body), the shape must match.
    """
    client = TestClient(app, raise_server_exceptions=False)
    query = PAGE_QUERIES.get(path, "")
    first = client.get(path + query)
    new = client.get(namespaced_path(path) + query)
    second = client.get(path + query)
    assert first.status_code == 200, (path, first.status_code, first.text[:300])
    assert new.status_code == first.status_code, (namespaced_path(path), new.status_code)
    a, b, c = first.json(), new.json(), second.json()
    if a == c:
        assert b == a, f"{namespaced_path(path)} answered differently from {path}"
    else:
        assert _shape(b) in (_shape(a), _shape(c)), namespaced_path(path)


def test_a_namespaced_route_passes_its_query_parameters_through(app):
    client = TestClient(app, raise_server_exceptions=False)
    for path in ("/api/cycles", "/api/data/cycles"):
        assert client.get(path, params={"limit": "not-a-number"}).status_code == 422, path


# ------------------------------------------------------------------ the page
def test_the_page_reads_every_route_at_its_namespaced_path_and_no_old_path(app):
    asked = {u.split("?", 1)[0] for u in fetched_paths()}
    api_asked = {u for u in asked if u.startswith("/api/")
                and not any(u.startswith(p) for p in ACTION_ROUTE_PREFIXES)}
    old = sorted(u for u in api_asked if not NAMESPACED.match(u))
    assert not old, f"the page still reads an old path: {old}"
    served = set(_api_routes(app))
    unserved = sorted(u for u in api_asked if u not in served)
    assert not unserved, f"the page reads a path the API does not serve: {unserved}"
    # Layout C, group 1, step 8 (26 Nov 2026, his answer 9): eight routes stay served and the page does not read them.
    stopped = {namespaced_path(p) for p in READS_STOPPED_ON_PURPOSE}
    unread = sorted({namespaced_path(p) for p in API_NAMESPACE} - api_asked - stopped)
    assert not unread, f"a namespaced route the page never reads: {unread}"
    assert not (stopped & api_asked), f"the page reads a route it stopped reading: {sorted(stopped & api_asked)}"


def test_every_url_the_page_fetches_is_answered_by_the_real_app(app):
    client = TestClient(app, raise_server_exceptions=False)
    urls = sorted(u for u in fetched_paths() if u.startswith("/api/")
                  and not any(u.startswith(p) for p in ACTION_ROUTE_PREFIXES))
    assert len(urls) == len(API_NAMESPACE) - len(READS_STOPPED_ON_PURPOSE), urls         # step 8: eight routes are served and not read
    for url in urls:
        response = client.get(url)
        assert response.status_code == 200, (url, response.status_code, response.text[:300])


def test_every_read_failure_lookup_names_a_path_the_page_fetches():
    asked = {u.split("?", 1)[0] for u in fetched_paths()}
    keys = re.findall(r"""readFail\[\s*["'`]([^"'`]+)["'`]\s*\]""", script_code())
    assert keys, "the page no longer looks up a read failure by path"
    for key in keys:
        assert key in asked, f"readFail[{key!r}] is never written: the page fetches no such path"


def test_every_old_path_still_answers(app):
    client = TestClient(app, raise_server_exceptions=False)
    for path in sorted(API_NAMESPACE):
        response = client.get(path + PAGE_QUERIES.get(path, ""))
        assert response.status_code == 200, (path, response.status_code)
