"""The URL namespace of the read-only API (segregation H, 12 Nov 2026).

The code is split three ways (``docs/SEGREGATION-PLAN-2026-11-11.md``): paper trading
(``tbot.paper_trading``, ``long_term`` only), shadow learning (``tbot.shadow_learning``),
and the common market data and infrastructure everything else is. Item 8 of that plan
splits the API the same way. Every ``/api/<name>`` route ALSO answers at
``/api/<bucket>/<name>``:

* ``/api/paper_trading/...`` -- the one strategy that places real paper orders;
* ``/api/shadow_learning/...`` -- the strategies that are computed and graded only;
* ``/api/data/...`` -- shared data, the real-order ledger, risk, health, the LLM review
  layer and the cross-strategy summaries.

The classification is the one in ``docs/audit/research/segregation-prep-H-2026-11-11.md``.
The ledger routes (positions, trades, pnl, money_confidence) are common because the
ledger tables under them stay unsplit (Group E). The cross-strategy summaries (potential,
strategy_status, features, confidence) and ``/api/switches`` are common because each
serves every strategy in one answer. ``/api/parameter_proposals`` is common because
``tbot.learning.parameter_tuner`` stays common (plan, bucket 1b). ``/api/signals`` is
shadow learning: the prep's route table and its 13-route count put it there, although
one of its notes also listed it with the common summaries.

**This is additive.** The prefixed route is a second route to the SAME handler
(``add_namespaced_aliases``), so the two paths cannot answer differently. The old path
stays live as an alias until every caller has moved: the page reads the new paths, and
``scripts/why_no_order.sh``, ``scripts/ten_seconds.sh`` and other tools still read the
old ones. Retiring the old paths is a separate, later change.

**Not namespaced, on purpose.** ``/`` is the page itself: it reads all three buckets, it
is not data, and its URL is the one the operator opens. FastAPI's own routes
(``/api/docs``, ``/openapi.json``, ``/docs/oauth2-redirect``, ``/redoc``) and the
``/static`` mount are framework plumbing. None of them moves.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import APIRoute

PAPER_TRADING = "paper_trading"
SHADOW_LEARNING = "shadow_learning"
DATA = "data"
BUCKETS = (PAPER_TRADING, SHADOW_LEARNING, DATA)

#: Every ``/api`` route the dashboard API serves, and the bucket it belongs to.
#: ``tests/test_every_api_route_answers_at_its_old_path_and_its_namespaced_path.py``
#: fails the build when a served route is missing here, so a new route must be
#: classified when it is added.
API_NAMESPACE: dict[str, str] = {
    # -- paper trading: long_term, the one strategy placing real paper orders
    "/api/long_term": PAPER_TRADING,
    # -- shadow learning
    "/api/drive_earn_back": SHADOW_LEARNING,
    "/api/opening_drive": SHADOW_LEARNING,
    "/api/macd_rsi": SHADOW_LEARNING,
    "/api/watch_macd_rsi": SHADOW_LEARNING,
    "/api/lab": SHADOW_LEARNING,
    "/api/model_proposed_books": SHADOW_LEARNING,
    "/api/shadow": SHADOW_LEARNING,
    "/api/shadow_pnl": SHADOW_LEARNING,
    "/api/shadow_auto_promotions": SHADOW_LEARNING,
    "/api/exit_arms": SHADOW_LEARNING,
    "/api/rule_loop": SHADOW_LEARNING,
    "/api/strategy_boxes": SHADOW_LEARNING,
    "/api/signals": SHADOW_LEARNING,
    # -- common: market data, the ledger, risk, health, review, summaries
    "/api/status": DATA,
    "/api/drawdown": DATA,
    "/api/account": DATA,
    "/api/forecast": DATA,
    "/api/positions": DATA,
    "/api/freshness": DATA,
    "/api/quote": DATA,
    "/api/potential": DATA,
    "/api/pnl": DATA,
    "/api/parameter_proposals": DATA,
    "/api/trades": DATA,
    "/api/all_trades": DATA,
    "/api/money_confidence": DATA,
    "/api/webull": DATA,
    "/api/protection": DATA,
    "/api/health": DATA,
    "/api/market": DATA,
    "/api/news": DATA,
    "/api/contracts": DATA,
    "/api/watchlist": DATA,
    "/api/resilience": DATA,
    "/api/blockers": DATA,
    "/api/news_to_trade": DATA,
    "/api/regime": DATA,
    "/api/intraday": DATA,
    "/api/precedent": DATA,
    "/api/confidence": DATA,
    "/api/learning": DATA,
    "/api/cycles": DATA,
    "/api/refusals": DATA,
    "/api/premarket": DATA,
    "/api/research_daily": DATA,
    "/api/cost_alternatives": DATA,
    "/api/event_study": DATA,
    "/api/llm_council": DATA,
    "/api/daily_review": DATA,
    "/api/llm_console": DATA,
    "/api/switches": DATA,
    "/api/router": DATA,
    "/api/features": DATA,
    "/api/strategy_status": DATA,
}


def namespaced_path(path: str) -> str:
    """``/api/<name>`` -> ``/api/<bucket>/<name>``. A path not in the table raises KeyError."""
    return f"/api/{API_NAMESPACE[path]}/{path.removeprefix('/api/')}"


def add_namespaced_aliases(app: FastAPI) -> int:
    """Register ``/api/<bucket>/<name>`` beside every classified ``/api/<name>`` route.

    Each alias is built FROM the existing route: the same endpoint function, methods,
    response model and response class, so it runs the same handler with the same query
    parameters. Call this after every route is registered. Returns how many it added.
    """
    added = 0
    for route in list(app.router.routes):
        if not isinstance(route, APIRoute) or route.path not in API_NAMESPACE:
            continue
        app.add_api_route(
            namespaced_path(route.path),
            route.endpoint,
            methods=sorted(route.methods),
            response_model=route.response_model,
            status_code=route.status_code,
            tags=route.tags,
            dependencies=route.dependencies,
            summary=route.summary,
            description=route.description,
            response_description=route.response_description,
            responses=route.responses,
            deprecated=route.deprecated,
            operation_id=route.operation_id,
            response_model_include=route.response_model_include,
            response_model_exclude=route.response_model_exclude,
            response_model_by_alias=route.response_model_by_alias,
            response_model_exclude_unset=route.response_model_exclude_unset,
            response_model_exclude_defaults=route.response_model_exclude_defaults,
            response_model_exclude_none=route.response_model_exclude_none,
            include_in_schema=route.include_in_schema,
            response_class=route.response_class,
            name=route.name,
            openapi_extra=route.openapi_extra,
        )
        added += 1
    return added
