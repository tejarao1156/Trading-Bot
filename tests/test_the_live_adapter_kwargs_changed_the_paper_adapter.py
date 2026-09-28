"""Requirement zero for RM-E: with no new keyword, nothing about the paper
adapter is different (design section 6.2, "Paper effect: none. The defaults are
today's values"), and the production request budget is a row value.

Every default the constructor had before RM-E is pinned here, so a later edit
that moves one fails by name instead of by a changed session. The one-off
byte-for-byte comparison against the pre-RM-E file was run separately at
authoring time and is recorded in the commit message; this file is what stays.
"""
import inspect
import math

import pytest

from tbot.broker.base import BrokerError
from tbot.broker.webull import (
    DEFAULT_ENDPOINT,
    DEFAULT_REGION,
    LIVE_ENDPOINT,
    LIVE_ENDPOINTS,
    LIVE_PROTECTIVE_VENUE_BUDGET_LIMIT,
    LIVE_PROTECTIVE_VENUE_BUDGET_WINDOW_S,
    LIVE_VENUE_LABEL,
    PAPER_ENDPOINTS,
    PROTECTIVE_VENUE_BUDGET_LIMIT_60S,
    VENUE,
    WebullBroker,
    webull_credentials,
)
from tests.test_webull_broker import CREDS, FakeVenue, broker

# The constructor's signature immediately before RM-E: every keyword and its
# default. (Callables and the sentinel-free ones are compared by name.)
PRE_RM_E_DEFAULTS = {
    "endpoint": DEFAULT_ENDPOINT,
    "region": DEFAULT_REGION,
    "symbol_market": "US",
    "commission_per_contract": None,
    "venue_fee_per_contract": None,
    "protective_orders_enabled": False,
    "protective_venue_budget_limit_60s": 30,
    "true_leg_quantity": False,
    "session_scoped_protective_coid": False,
    "orders": None,
    "clock": None,
}


def test_a_default_of_the_paper_adapter_changed():
    params = inspect.signature(WebullBroker.__init__).parameters
    for name, default in PRE_RM_E_DEFAULTS.items():
        assert params[name].default == default, name
    for name in ("app_key", "app_secret", "account_id"):
        assert params[name].default is inspect.Parameter.empty
    # The new keywords exist, are keyword-only, and default to today's values.
    assert params["allowed_endpoints"].default is PAPER_ENDPOINTS
    assert params["venue_label"].default == VENUE == "webull"
    assert params["unknown_figure"].default is None
    assert params["protective_venue_budget_window_s"].default == 60.0
    assert all(params[n].kind is inspect.Parameter.KEYWORD_ONLY
               for n in ("allowed_endpoints", "venue_label", "unknown_figure",
                         "protective_venue_budget_window_s"))


def test_the_default_construction_is_the_paper_adapter_it_was():
    adapter = broker(FakeVenue())
    assert adapter.venue == "webull"
    assert adapter._endpoint == DEFAULT_ENDPOINT
    assert adapter._region == DEFAULT_REGION
    assert adapter._venue_budget._limit == PROTECTIVE_VENUE_BUDGET_LIMIT_60S == 30
    assert adapter._venue_budget._window_s == 60.0
    assert adapter._unknown_figure is None


def test_the_default_adapter_built_from_the_paper_reader_is_unchanged():
    env = {"WEBULL_APP_KEY_PAPER": "k", "WEBULL_APP_SECRET_PAPER": "s",
           "WEBULL_ACCOUNT_ID_PAPER": "a"}
    creds = webull_credentials(env)
    assert creds["endpoint"] == DEFAULT_ENDPOINT
    assert WebullBroker(**creds).venue == "webull"


def test_a_default_adapter_stamped_a_fill_with_another_label():
    from tests.test_webull_broker import TRADING_TS, detail, intent
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.42)])
    ticks = iter(range(10_000))
    adapter = WebullBroker(**CREDS, orders=venue, clock=lambda: TRADING_TS,
                           monotonic=lambda: float(next(ticks)),
                           sleep=lambda _s: None)
    order = adapter.submit(intent(), "entry|k")
    assert order.venue == "webull"


# ------------------------------------------------ the production budget
def test_the_production_budget_is_the_documented_two_calls_in_two_seconds():
    assert LIVE_PROTECTIVE_VENUE_BUDGET_LIMIT == 2
    assert LIVE_PROTECTIVE_VENUE_BUDGET_WINDOW_S == 2.0
    assert PROTECTIVE_VENUE_BUDGET_LIMIT_60S == 30, "the sandbox figure stays"


def _live(**kw):
    ticks = {"t": 0.0}
    adapter = WebullBroker(
        app_key="k", app_secret="s", account_id="a", endpoint=LIVE_ENDPOINT,
        allowed_endpoints=LIVE_ENDPOINTS, venue_label=LIVE_VENUE_LABEL,
        monotonic=lambda: ticks["t"], **kw)
    return adapter, ticks


def test_the_sandbox_budget_governed_the_production_endpoint():
    """A live adapter built with no budget keyword at all (the way the
    ``webull_live_credentials`` docstring says to build one) must carry the
    production figure -- 2 calls per 2 s -- not the sandbox's 30 per 60 s. With
    the sandbox figure a burst of 20 reads still lets an optional call through,
    exactly the burst production rejects with a 429."""
    prod, ticks = _live()
    assert prod._venue_budget._limit == LIVE_PROTECTIVE_VENUE_BUDGET_LIMIT
    assert prod._venue_budget._window_s == LIVE_PROTECTIVE_VENUE_BUDGET_WINDOW_S
    prod._venue_budget.record("detail")
    assert prod._venue_budget.allow("detail", risk_reducing=False) is True
    prod._venue_budget.record("detail")
    assert prod._venue_budget.allow("detail", risk_reducing=False) is False
    assert prod._venue_budget.allow("detail", risk_reducing=True) is True, (
        "an exit is never held back by the budget")
    ticks["t"] = 2.5                      # the window has rolled
    assert prod._venue_budget.allow("detail", risk_reducing=False) is True


def test_a_caller_loosened_the_live_budget():
    """The live host is coupled to the production budget inside the
    constructor: a caller that names the sandbox's looser figures (or any
    other) gets the production ones, because the budget is not the caller's to
    choose on the real-money host."""
    loose, _ = _live(protective_venue_budget_limit_60s=1000,
                     protective_venue_budget_window_s=60.0)
    assert loose._venue_budget._limit == LIVE_PROTECTIVE_VENUE_BUDGET_LIMIT
    assert loose._venue_budget._window_s == LIVE_PROTECTIVE_VENUE_BUDGET_WINDOW_S


def test_the_paper_adapter_budget_is_still_the_callers():
    """Requirement zero: the paper adapter honours the budget keywords it
    always did (the production figure is applied to the live host only)."""
    custom = WebullBroker(app_key="k", app_secret="s", account_id="a",
                          protective_venue_budget_limit_60s=7,
                          protective_venue_budget_window_s=5.0)
    assert custom._venue_budget._limit == 7
    assert custom._venue_budget._window_s == 5.0


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan, math.inf, "2", None, True])
def test_a_budget_window_that_never_limits_was_accepted(bad):
    """A window of zero prunes every call as it is made: a budget that never
    refuses anything, silently."""
    with pytest.raises(BrokerError):
        WebullBroker(app_key="k", app_secret="s", account_id="a",
                     protective_venue_budget_window_s=bad)


# --------------------------------------------- what the module must not do
def _module_level_imports(tree):
    """Every import that runs when the module is imported: anywhere outside a
    function or lambda body, so ``try:``/``if:``/``with:``/class blocks at module
    level count. Returns (top_level_package, full_name) pairs."""
    import ast
    found = []

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef
                          | ast.Lambda):
                continue
            if isinstance(child, ast.Import):
                found.extend((a.name.split(".")[0], a.name) for a in child.names)
            elif isinstance(child, ast.ImportFrom) and child.level == 0:
                mod = child.module or ""
                found.append((mod.split(".")[0], mod))
            visit(child)
    visit(tree)
    return found


def _function_level_imports(tree):
    import ast
    found = []
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(fn):
                if isinstance(node, ast.ImportFrom) and node.level == 0:
                    found.append((node.module or "").split(".")[0])
                elif isinstance(node, ast.Import):
                    found.extend(a.name.split(".")[0] for a in node.names)
    return found


def test_the_live_adapter_imported_the_sdk_trade_client_at_import():
    """The SDK's TradeClient is built lazily in ``_api``; any module-level
    import of the ``webull`` package -- ``import webull``, ``from webull import
    X``, ``from webull.trade... import``, at the top or inside a module-level
    ``try`` -- would make merely importing the adapter reach the trading SDK."""
    import ast
    import pathlib

    import tbot.broker.webull as mod
    tree = ast.parse(pathlib.Path(mod.__file__).read_text())
    eager = [full for top, full in _module_level_imports(tree) if top == "webull"]
    assert eager == [], eager
    # Not vacuous: the SDK really is imported, lazily, inside functions.
    assert "webull" in _function_level_imports(tree)


@pytest.mark.parametrize("source", [
    "import webull\n",
    "import webull.trade.trade_client\n",
    "from webull import TradeClient\n",
    "from webull.trade.trade_client import TradeClient\n",
    "try:\n    from webull import TradeClient\nexcept ImportError:\n    pass\n",
    "if True:\n    import webull as w\n",
])
def test_the_eager_import_check_sees_every_spelling(source):
    """The check itself must catch each spelling, or the test above proves
    nothing about a module-level ``from webull import X``."""
    import ast
    eager = [f for top, f in _module_level_imports(ast.parse(source))
             if top == "webull"]
    assert eager, source


def test_the_eager_import_check_ignores_lazy_imports():
    import ast
    lazy = "def f():\n    from webull.trade.trade_client import TradeClient\n"
    assert _module_level_imports(ast.parse(lazy)) == []
