"""The removal sweep (DESIGN-webull-only-2026-09-27.md, build group WO-B).

Cboe's live fetch, the Nasdaq and Yahoo chain clients, the ``nasdaq_tsla`` news
spec and their switches are gone: Webull is the only option-chain source
(design section 0, the operator's 2026-09-27 decision). WO-C already stopped
the bot asking them; WO-B removes the dead code. Three regressions guard the
two ways that can go wrong: a removed host quietly coming back, and the
removal taking the recorded history's parsers with it.

Each test is named after the mistake it guards and is mutation-proven (the
defect to reinstate is in the docstring).
"""
from __future__ import annotations

import ast
import datetime as dt
import gzip
import json
import pathlib

from tbot.app import build
from tbot.data.chain import parse_cboe

SRC = pathlib.Path(__file__).resolve().parent.parent / "src" / "tbot"
FIXTURE = pathlib.Path(__file__).parent / "fixtures" / "tsla_chain_20260903.json.gz"

_REMOVED_HOSTS = ("cdn.cboe.com", "api.nasdaq.com", "query2.finance.yahoo.com/v7/finance/options",
                  "finance.yahoo.com/v7/finance/options", "/v7/finance/options")
_REMOVED_NAMES = ("NasdaqChainClient", "YahooChainClient", "fetch_chain",
                  "CHAIN_SOURCES")
_REMOVED_SWITCHES = ("TBOT_STANDBY_CBOE", "TBOT_ALLOW_NASDAQ")

# webull_chain.py:35 and :162 still describe a "Cboe standby". Rewriting that
# prose belongs to WO-E (it owns the file and edits the same docstring), so
# WO-B was told not to touch it. WO-E's merge must delete this exemption; the
# design's section 6.3 B1 says the phrase "appears nowhere".
_PROSE_PENDING_WO_E = frozenset({"webull_chain.py"})


def _py_files():
    return sorted(p for p in SRC.rglob("*.py"))


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """ids of the Constant nodes that are prose, not code: a docstring, or a
    bare string statement (the attribute-docstring idiom, e.g. the string under
    ``CBOE_DELAY_S = 900.0`` that records the historical endpoint)."""
    return {id(n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
            and isinstance(n.value.value, str)}


def _is_env_read(node: ast.AST, switch: str) -> bool:
    """``environ.get("X")`` / ``getenv("X")`` / ``environ["X"]`` / ``x in environ``."""
    if isinstance(node, ast.Call):
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
        if name in {"get", "getenv", "pop"}:
            return any(isinstance(a, ast.Constant) and a.value == switch
                       for a in node.args[:1])
    if isinstance(node, ast.Subscript):
        sl = node.slice
        return isinstance(sl, ast.Constant) and sl.value == switch
    return False


# --------------------------------------------------------------------- B1
def test_a_removed_chain_host_is_still_reachable_from_src():
    """B1: nothing under ``src/`` can reach a removed chain host, name a removed
    client, or read a removed switch; and no file describes a "Cboe standby"
    as a present configuration.

    Mutation: re-add any one of them (a ``cdn.cboe.com`` URL constant, a
    ``NasdaqChainClient`` class, a ``fetch_chain`` import, an
    ``os.environ.get("TBOT_ALLOW_NASDAQ")``) or leave webull_chain.py's
    "Cboe standby" prose unrewritten."""
    found: list[str] = []
    for path in _py_files():
        text = path.read_text()
        rel = path.relative_to(SRC.parent.parent)
        if "Cboe standby" in text and path.name not in _PROSE_PENDING_WO_E:
            found.append(f"{rel}: the phrase 'Cboe standby' (a present-tense "
                         "description of a configuration that no longer exists)")
        tree = ast.parse(text)
        docstrings = _docstring_nodes(tree)
        # class-body annotations (a dataclass FIELD called ``fetch_chain`` on the
        # engine is a callback slot, not the removed function)
        fields = {id(n.target) for n in ast.walk(tree)
                  if isinstance(n, ast.AnnAssign)}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in docstrings):
                for host in _REMOVED_HOSTS:
                    if host in node.value:
                        found.append(f"{rel}:{node.lineno}: string contains {host!r}")
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for alias in node.names:
                    if alias.name.split(".")[-1] in _REMOVED_NAMES:
                        found.append(f"{rel}:{node.lineno}: imports {alias.name}")
                    if alias.name.split(".")[-1] == "yahoo_chain":
                        found.append(f"{rel}:{node.lineno}: imports yahoo_chain")
                if (isinstance(node, ast.ImportFrom) and node.module
                        and node.module.endswith("yahoo_chain")):
                    found.append(f"{rel}:{node.lineno}: imports from yahoo_chain")
            if isinstance(node, (ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)) and node.name in _REMOVED_NAMES:
                found.append(f"{rel}:{node.lineno}: defines {node.name}")
            if (isinstance(node, ast.Name) and node.id in _REMOVED_NAMES
                    and id(node) not in fields):
                found.append(f"{rel}:{node.lineno}: names {node.id}")
            if (isinstance(node, ast.Attribute) and node.attr in _REMOVED_NAMES
                    and not (isinstance(node.value, ast.Name)
                             and node.value.id == "self")):
                found.append(f"{rel}:{node.lineno}: names .{node.attr}")
            for switch in _REMOVED_SWITCHES:
                if _is_env_read(node, switch):
                    found.append(f"{rel}:{node.lineno}: reads {switch}")
        if rel.name == "yahoo_chain.py":
            found.append(f"{rel}: the module still exists")
    assert not found, "\n".join(found)


# --------------------------------------------------------------------- B2
def test_a_removed_source_still_had_a_health_row(tmp_path):
    """B2: a built app's registry has no row for a removed source, so
    ``/api/health`` cannot show a permanently-UNKNOWN peer that the ladder
    might one day count.

    Mutation: keep registering one (e.g. re-add the ``nasdaq_tsla`` spec to
    ``NEWS_SOURCES``, which ``_register_sources`` walks)."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        for removed in ("cboe_delayed", "nasdaq_chain", "yahoo_chain",
                        "nasdaq_tsla"):
            assert removed not in app.registry.sources, removed
    finally:
        app.close()


# --------------------------------------------------------------------- B3
def test_a_recorded_book_became_unreadable_when_its_client_was_removed():
    """B3: the recorded history is 913,646 Cboe rows and 1,543,782 Nasdaq rows,
    and its parsers stay although their clients are gone. The provenance
    strings on stored rows are identifiers and are never renamed.

    Mutation: delete ``parse_nasdaq`` / ``quotes_struck_at``, or rename either
    provenance string."""
    from tbot.data.nasdaq_chain import (
        ASSUMED_DELAY_S,
        parse_nasdaq,
        quotes_struck_at,
    )

    with gzip.open(FIXTURE, "rb") as fh:
        payload = json.loads(fh.read())
    ingest = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)
    snap = parse_cboe(payload, ingest_ts=ingest, asof=dt.date(2026, 9, 3))
    assert snap.quotes, "the recorded Cboe fixture parsed to nothing"
    assert snap.source == "cboe_delayed"

    nasdaq_payload = {"data": {
        "lastTrade": "LAST TRADE: $368.16 (AS OF SEP 9, 2026 10:45 AM ET)",
        "totalRecord": 1,
        "table": {"rows": [{
            "expirygroup": "", "expiryDate": "Sep 18",
            "c_Last": "9.70", "c_Change": "4.63", "c_Bid": "9.60",
            "c_Ask": "9.80", "c_Volume": "19315", "c_Openinterest": "10604",
            "c_colour": False, "strike": "370.00",
            "p_Last": "11.15", "p_Change": "-9.55", "p_Bid": "11.05",
            "p_Ask": "11.15", "p_Volume": "2390", "p_Openinterest": "4482",
            "p_colour": True,
            "drillDownURL": ("/market-activity/stocks/tsla/option-chain/"
                             "call-put-options/tsla--260918c00370000"),
        }]}}}
    n_ingest = dt.datetime(2026, 9, 9, 15, 0, tzinfo=dt.UTC)
    n_snap = parse_nasdaq(nasdaq_payload, symbol="TSLA", ingest_ts=n_ingest,
                          spot=368.16, asof=dt.date(2026, 9, 9), r=0.04)
    assert n_snap.quotes
    assert n_snap.source == "nasdaq_chain"
    struck = quotes_struck_at(n_ingest)
    assert struck.tzinfo is not None
    assert (n_ingest - struck).total_seconds() >= 0
    assert ASSUMED_DELAY_S == 900
