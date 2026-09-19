"""The quotes reader cannot place an order, and the build fails if it ever could.

**Why this file is severe about one thing.** The operator's intent is real market
data with paper execution, which is sound. It is dangerous for a reason that was
measured rather than assumed on 2026-09-18:

    api.webull.com          HTTP 401 with sandbox keys -- and it is the
                            REAL-MONEY TRADING host
    data-api.webull.com     connect timeout, no response
    quotes-api.webull.com   does not resolve

An earlier plan recorded `data-api.webull.com` as a quotes-only host so that
production credentials could be confined somewhere harmless. That host does not
work. **Production quotes and production orders come from the same endpoint.**
The confinement cannot be done by hostname, so it is done in code -- and a
guarantee that lives in code needs a test that reads the code, not a convention
that needs remembering.

Every test here is named after the way that goes wrong.
"""
import ast
import datetime as dt
import pathlib

import pytest

from tbot.data.webull_quotes import (
    ARM_KEY,
    DEFAULT_DATA_ENDPOINT,
    WebullQuotes,
    quote_from_snapshot,
)

MODULE = pathlib.Path("src/tbot/data/webull_quotes.py")

# The real shape, captured from a live HTTP 200 against api.sandbox.webull.com
# on 2026-09-18. Kept verbatim so the parser is tested against what the venue
# actually sends rather than against what this file imagines it sends.
LIVE_ROW = {
    "symbol": "TSLA260921C00370000", "price": "1.42", "open": "4.24",
    "high": "5.00", "low": "1.04", "volume": "39126", "change": "-1.97",
    "close": "1.42", "gamma": "0.037", "delta": "0.2627", "rho": "0.0026",
    "theta": "-0.5023", "vega": "0.1079", "bid": "1.40", "ask": "1.42",
    "instrument_id": "1063479524", "pre_close": "3.39",
    "change_ratio": "-0.581121", "last_trade_time": 1789761599000,
    "strike_price": "370.00", "imp_vol": "0.2663", "open_interest": "3270",
    "quote_time": 1789761599000, "ask_size": "2", "bid_size": "1",
    "deal_amount": "83949.18", "delay_minutes": 15,
}


def _tree() -> ast.Module:
    return ast.parse(MODULE.read_text())


# ------------------------------------------------------- it cannot ever trade
def test_the_quotes_reader_defines_no_way_to_place_an_order():
    """On production the quotes host IS the real-money order host, so the only
    thing separating a quote from a trade is which methods exist."""
    forbidden = {"submit", "place", "place_order", "cancel", "cancel_order",
                 "preview", "preview_order", "replace", "modify", "sell", "buy"}
    defined = {n.name for n in ast.walk(_tree())
               if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
    assert not (defined & forbidden), (
        f"the quotes reader defines {sorted(defined & forbidden)} -- on "
        "production that endpoint takes real money")


def test_the_quotes_reader_never_imports_the_trading_client():
    """A `TradeClient` built on these credentials is a real-money order path.

    Checked by AST rather than by grep, so a comment or a docstring mentioning
    the name cannot satisfy it and cannot break it either.
    """
    imported: set[str] = set()
    for node in ast.walk(_tree()):
        if isinstance(node, ast.ImportFrom):
            imported.update(a.name for a in node.names)
            imported.add(node.module or "")
        elif isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    bad = {n for n in imported if "trade" in n.lower()}
    assert not bad, f"the quotes reader imports {sorted(bad)}"


def test_the_quotes_reader_holds_no_account_for_an_order_to_reach():
    """No account id on the class: an order needs somewhere to go, and there is
    nowhere. Defence in depth behind the two tests above."""
    src = MODULE.read_text()
    assert "account_id" not in src and "WEBULL_ACCOUNT_ID" not in src


def test_the_trading_adapter_still_points_at_the_sandbox():
    """The other half of the separation, and the half that costs real money if
    it slips. Nothing in this work may move the ORDER path to production."""
    from tbot.broker.webull import DEFAULT_ENDPOINT

    assert DEFAULT_ENDPOINT == "api.sandbox.webull.com", (
        f"the trading adapter now defaults to {DEFAULT_ENDPOINT!r} -- orders "
        "would be real money")


# ------------------------------------------------------------ separate credentials
def test_the_quotes_reader_refuses_to_borrow_the_trading_credentials():
    """`WEBULL_APP_KEY` is the variable the broker trades with and it points at
    the sandbox. If the quotes reader fell back to it, a production data key
    dropped into the wrong variable would reach the order path."""
    armed_but_no_data_keys = {
        ARM_KEY: "1",
        "WEBULL_APP_KEY": "trading-key", "WEBULL_APP_SECRET": "trading-secret",
    }
    assert WebullQuotes.from_env(armed_but_no_data_keys) is None

    src = MODULE.read_text()
    assert '"WEBULL_APP_KEY"' not in src, \
        "the quotes reader reads the trading credential"


def test_it_ships_disarmed_so_a_container_cannot_reach_the_venue():
    """Arming is a host action, like TBOT_ALLOW_WEBULL and
    TBOT_PROTECTIVE_ORDERS_ENABLED. Credentials merely being present is not a
    decision to use them."""
    assert WebullQuotes.from_env({}) is None
    assert WebullQuotes.from_env({
        "WEBULL_DATA_APP_KEY": "k", "WEBULL_DATA_APP_SECRET": "s"}) is None
    built = WebullQuotes.from_env({
        ARM_KEY: "1", "WEBULL_DATA_APP_KEY": "k",
        "WEBULL_DATA_APP_SECRET": "s"})
    assert isinstance(built, WebullQuotes)


def test_it_defaults_to_the_sandbox_endpoint_not_production():
    """Production is where real money lives. Pointing at it is an explicit
    operator act, never a default this code chose for them."""
    assert DEFAULT_DATA_ENDPOINT == "api.sandbox.webull.com"


# --------------------------------------------------------------- parsing
def test_a_live_row_becomes_a_quote_carrying_the_sizes_nothing_else_publishes():
    """The whole reason this module exists: no free chain publishes sizes, which
    is why every one of the book's thirteen round trips is a one-lot."""
    snap = quote_from_snapshot(LIVE_ROW)
    assert snap is not None
    q = snap.quote
    assert q.occ_symbol == "TSLA260921C00370000"
    assert (q.root, q.right, q.strike) == ("TSLA", "C", 370.0)
    assert q.expiry == dt.date(2026, 9, 21)
    assert (q.bid, q.ask) == (1.40, 1.42)
    assert (q.bid_size, q.ask_size) == (1.0, 2.0)
    assert q.open_interest == 3270.0 and q.open_interest_known
    assert q.delta == pytest.approx(0.2627)
    assert q.vega_known


def test_the_vendor_timestamp_is_aware_and_the_declared_delay_is_reported():
    """`quote_time` is the first true thing R9's freshness gate could read: it
    has fired 0 times in 1,512 cycles because staleness is assumed, not
    measured. And 15 is reported as 15 -- never rounded to 'real time'."""
    snap = quote_from_snapshot(LIVE_ROW)
    assert snap.quote_time is not None
    assert snap.quote_time.tzinfo is not None, "a naive stamp belongs to no zone"
    assert snap.delay_minutes == 15.0


def test_an_absent_size_is_unknown_and_never_zero():
    """Yahoo publishes no sizes and reading that as zero made every order
    unfillable. The same mistake must not arrive through a new door."""
    row = dict(LIVE_ROW)
    del row["bid_size"]
    row["ask_size"] = ""
    snap = quote_from_snapshot(row)
    assert snap.quote.bid_size is None and snap.quote.ask_size is None


def test_an_absent_greek_is_flagged_rather_than_silently_zero():
    row = dict(LIVE_ROW)
    del row["vega"]
    del row["open_interest"]
    snap = quote_from_snapshot(row)
    assert snap.quote.vega_known is False
    assert snap.quote.open_interest_known is False


def test_a_row_without_a_two_sided_quote_is_refused_rather_than_invented():
    """A partially invented quote makes a vendor outage indistinguishable from a
    wide market."""
    for missing in ("bid", "ask", "symbol"):
        row = dict(LIVE_ROW)
        del row[missing]
        assert quote_from_snapshot(row) is None, f"{missing} was invented"


def test_an_unreadable_symbol_is_dropped_not_guessed():
    assert quote_from_snapshot({**LIVE_ROW, "symbol": "not-an-occ"}) is None


# ------------------------------------------------------------- degraded mode
def test_a_vendor_failure_returns_nothing_and_never_raises():
    """A source that can fail the cycle is a new way to stop trading. The chain
    the bot already trusts is untouched, so the degraded mode is 'no sizes this
    cycle', not 'no chain'."""
    class Boom:
        def get_option_snapshot(self, symbols, category):
            raise RuntimeError("vendor down")

    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = Boom()
    assert q.snapshot(["TSLA260921C00370000"]) == {}


def test_a_symbol_the_vendor_skipped_is_absent_rather_than_empty():
    """Silence must not read as a market with no bid."""
    class Partial:
        def get_option_snapshot(self, symbols, category):
            return [LIVE_ROW]

    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = Partial()
    out = q.snapshot(["TSLA260921C00370000", "TSLA260921P00350000"])
    assert set(out) == {"TSLA260921C00370000"}


def test_no_symbols_asks_the_vendor_nothing():
    class Never:
        def get_option_snapshot(self, symbols, category):  # pragma: no cover
            raise AssertionError("the vendor was called with an empty list")

    q = WebullQuotes(app_key="k", app_secret="s")
    q._api = Never()
    assert q.snapshot([]) == {}


def test_incomplete_credentials_are_refused_at_construction():
    with pytest.raises(ValueError):
        WebullQuotes(app_key="", app_secret="s")


# ------------------------------------------------------------------ the cap
def test_the_twenty_symbol_cap_is_written_down_where_a_caller_will_see_it():
    """Measured against the live venue on 2026-09-18:

        n=20  HTTP 200
        n=25  HTTP 417  "symbols size must be between 1 and 20"

    This is the number that decides Webull cannot replace the chain: 2,212
    contracts at 20 per request is 111 requests a cycle. A caller that chunks
    at the wrong size gets a 417 mid-session, so the limit belongs in the
    module, not only in a PRD.
    """
    src = MODULE.read_text()
    assert "20" in src and "111" in src, (
        "the batch cap and what it implies are not recorded in the module")


def test_exactly_one_place_in_the_live_path_reads_this_module():
    """This replaces ``test_nothing_in_the_live_path_reads_this_module_yet``,
    which that test's own message asked for the moment the wiring existed.

    The wiring is one line in ``app.build`` and nothing else, and keeping it to
    one line is the safety property. On production the quotes host and the
    real-money order host are the same endpoint, so every additional module
    that can construct this class is another place a credential can be handed
    to the wrong client. The trading loop holds no Webull type at all: it asks
    for ``overlays`` and hands the result to ``data.quote_overlay``, which
    knows nothing about any venue.
    """
    import subprocess
    hits = sorted(h for h in subprocess.run(
        ["grep", "-rln", "--exclude-dir=__pycache__", "webull_quotes", "src/"],
        capture_output=True, text=True).stdout.split()
        if not h.endswith(".pyc"))
    assert hits == ["src/tbot/app.py", "src/tbot/data/webull_quotes.py"], (
        f"webull_quotes is now read by {hits}. Every reader is a place the "
        "quotes credentials can reach a client that trades; if a new one is "
        "deliberate, say here why it cannot construct an order path")

    app_src = pathlib.Path("src/tbot/app.py").read_text()
    assert app_src.count("WebullQuotes.from_env") == 1, (
        "the quotes reader is constructed in more than one place in the loop")
    assert "WebullQuotes(" not in app_src, (
        "the loop builds the reader directly, bypassing the arming check that "
        "`from_env` is the only place to make")
    assert "WebullQuotes.from_env(env)" in app_src, (
        "the loop builds the reader some way other than the disarmed-by-default "
        "one, so a host that never armed it could reach the venue")


def test_the_loop_ships_disarmed_so_an_unasked_host_reaches_no_venue():
    """`build` must produce a working application with no quotes source at all.

    Arming is a host action. The failure this guards is the one that costs
    money rather than data: a default that reaches a venue from every container
    and every CI run that installs the package.
    """
    import inspect

    from tbot.app import build

    src = inspect.getsource(build)
    assert "WebullQuotes.from_env(env)" in src
    # `from_env` returns None unless ARM_KEY is set, and the overlay is a no-op
    # on None. Both halves asserted, because either alone is satisfiable by a
    # version that reaches the venue.
    assert WebullQuotes.from_env({}) is None
    assert "if measured_quotes is None or snap is None" in src, (
        "an unarmed host must short-circuit before anything is asked")
