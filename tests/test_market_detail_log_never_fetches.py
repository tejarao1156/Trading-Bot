"""MarketDetailLog must never fetch anything (CLAUDE.md's "never a second fetch",
MARKET-DETAIL-LOG, 9 Nov 2026): every argument it is given is a snapshot the cycle
already fetched, and this module has no business importing anything that could ask
a venue, a chain vendor or any other network source for one of its own.

Structural, in the pattern of
``tests/test_model_proposed_books_cannot_reach_the_live_desk.py``: checked by
reading imports out of the AST, not by trusting the module's own docstring.
"""
from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

MODULE_PATH = SRC / "storage" / "market_detail_log.py"

# Every module under `tbot.data` that can actually reach a network source or a
# venue. Deliberately excludes `tbot.data.chain` (the pure ChainSnapshot/
# OptionQuote dataclasses -- a data MODEL, not a data FETCH) and
# `tbot.data.events` (the earnings/deliveries calendar, read from a local table).
FETCH_CAPABLE = (
    "tbot.data.bar_aggregate", "tbot.data.bars", "tbot.data.chain_router",
    "tbot.data.databento", "tbot.data.databento_cli", "tbot.data.fetch",
    "tbot.data.nasdaq_chain", "tbot.data.news", "tbot.data.quote",
    "tbot.data.quote_overlay", "tbot.data.rates", "tbot.data.sources",
    "tbot.data.spot", "tbot.data.watch_bars", "tbot.data.webull_bars",
    "tbot.data.webull_chain", "tbot.data.webull_quotes",
)

# A blanket check against the network libraries themselves, independent of which
# in-tree module wraps them.
NETWORK_LIBRARIES = ("requests", "httpx", "urllib.request", "urllib3", "aiohttp",
                     "websockets", "websocket")


def _imports(path: pathlib.Path) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend((alias.name, node.lineno) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append((node.module, node.lineno))
    return out


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def test_the_module_exists_where_this_test_expects_it():
    assert MODULE_PATH.exists(), f"{MODULE_PATH} is not where this test expects it"


def test_market_detail_log_imports_no_fetch_capable_data_module():
    offenders = [
        f"{MODULE_PATH.name}:{line} imports {module}"
        for module, line in _imports(MODULE_PATH)
        if any(_under(module, prefix) for prefix in FETCH_CAPABLE)
    ]
    assert not offenders, "\n".join(offenders)


def test_market_detail_log_imports_no_network_library():
    offenders = [
        f"{MODULE_PATH.name}:{line} imports {module}"
        for module, line in _imports(MODULE_PATH)
        if any(_under(module, lib) for lib in NETWORK_LIBRARIES)
    ]
    assert not offenders, "\n".join(offenders)


def test_market_detail_log_imports_nothing_that_can_reach_a_venue_or_broker():
    """Same spirit as the model-layer import-boundary tests: a storage recorder
    that happened to import ``tbot.broker``/``tbot.engine`` would be one call
    away from placing or sizing an order, which this feature must never do."""
    live_order_path = ("tbot.engine", "tbot.risk", "tbot.paper_trading.risk", "tbot.broker", "tbot.capital")
    offenders = [
        f"{MODULE_PATH.name}:{line} imports {module}"
        for module, line in _imports(MODULE_PATH)
        if any(_under(module, prefix) for prefix in live_order_path)
    ]
    assert not offenders, "\n".join(offenders)


def test_record_s_own_signature_takes_snapshots_it_is_handed_not_anything_fetchable():
    """A direct, narrow proof beside the import check: ``record`` takes
    ``ChainSnapshot`` objects as plain arguments -- there is no symbol, "source",
    "client" or similar, that it could call out through even if one were
    imported later without updating this test."""
    import inspect

    from tbot.storage.market_detail_log import MarketDetailLog

    sig = inspect.signature(MarketDetailLog.record)
    params = set(sig.parameters) - {"self"}
    assert params == {"snap", "prior", "asof", "cycle_s"}
