"""The chain builder cannot reach the SDK or the broker, and the build fails
if it ever could.

``webull_chain.py`` is a pure builder handed a reader by someone else; it is
never the thing that holds credentials or talks to a venue. These tests read
the module rather than trust a comment, following the same pattern
``test_webull_quotes.py`` already uses for the reader itself -- a guarantee
that lives in code needs a test that reads the code.
"""
import ast
import pathlib
import subprocess

MODULE = pathlib.Path("src/tbot/data/webull_chain.py")


def _tree() -> ast.Module:
    return ast.parse(MODULE.read_text())


def _imported_names() -> set[str]:
    names: set[str] = set()
    for node in ast.walk(_tree()):
        if isinstance(node, ast.ImportFrom):
            names.update(a.name for a in node.names)
            names.add(node.module or "")
        elif isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
    return names


def test_the_chain_builder_can_reach_neither_the_sdk_nor_the_broker():
    """No ``webull.*`` SDK import and no ``tbot.broker`` import: this module
    decides *which* contracts to ask about, never *how* to reach a venue."""
    imported = _imported_names()
    bad = {n for n in imported
          if n == "webull" or n.startswith("webull.") or n == "tbot.broker"
          or n.startswith("tbot.broker.")}
    assert not bad, f"the chain builder imports {sorted(bad)}"


def test_the_chain_builder_defines_no_way_to_place_an_order():
    """The same reason ``webull_quotes.py`` refuses these names: on
    production the data host and the order host are the same endpoint, so the
    only thing separating a quote from a trade is which methods exist."""
    forbidden = {"submit", "place", "place_order", "cancel", "cancel_order",
                "preview", "preview_order", "replace", "modify", "sell", "buy"}
    defined = {n.name for n in ast.walk(_tree())
              if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
    assert not (defined & forbidden), (
        f"the chain builder defines {sorted(defined & forbidden)}")


def test_the_chain_builder_holds_no_account_for_an_order_to_reach():
    src = MODULE.read_text()
    assert "account_id" not in src and "WEBULL_ACCOUNT_ID" not in src


def test_the_chain_builder_never_names_the_credentialed_reader_module():
    """The credentialed reader's own safety test greps ``src/`` for its own
    module name and allows exactly two hits: itself, and the one line in
    ``app.py`` that constructs it. This file must never be a third -- not in
    an import, not in a comment, not in a docstring, because the test that
    protects the credentialed module cannot tell the difference and would
    stop protecting anything the day it started allowing a third hit by
    exception.
    """
    hits = sorted(
        h for h in subprocess.run(
            ["grep", "-rl", "--exclude-dir=__pycache__", "webull_quotes",
             "src/"], capture_output=True, text=True).stdout.split()
        if not h.endswith(".pyc"))
    assert str(MODULE) not in hits, (
        "webull_chain.py names the credentialed reader module by string; "
        "this is exactly the third hit test_webull_quotes.py refuses")


def test_the_chain_builder_reads_no_webull_credential_directly():
    """Every credential this project uses for Webull is named with the
    prefix ``WEBULL_``. The builder is handed a reader; it must never read
    one itself, which would mean it can be armed and dialled without going
    through that reader's own arming and safety checks at all."""
    src = MODULE.read_text()
    assert "WEBULL_" not in src, (
        "the chain builder references a Webull credential or endpoint "
        "variable directly, instead of only through the reader it is handed")


def test_an_unarmed_bot_built_the_chain_builder_or_its_reader(
    tmp_path, monkeypatch,
):
    """Requirement zero, for CONSTRUCTION: with the switches off -- the
    shipped default -- assembling the application on an unarmed host must
    still construct no chain builder and no Webull DATA reader. That much is
    unaffected by which sources back the router.

    What this test does NOT assert any more: that the router's fetcher list
    is unchanged unarmed. Before design `docs/audit/DESIGN-webull-only-2026-
    09-27.md` (WO-C, operator-approved 2026-09-27), Cboe/Nasdaq/Yahoo covered
    for an unarmed Webull, so the router asking only them was "exactly as
    before". With those removed, `webull_chain` is now registered and asked
    UNCONDITIONALLY (armed or not) -- its own §3.1 explains why requirement
    zero does not apply to the unarmed case any more: "no option source at
    all" must read as a degraded system, not a silently-unimpaired one, and
    that is the operator's approved decision, not a regression. C1
    (`tests/test_webull_only_no_book_minute.py::
    test_a_host_with_no_option_source_read_healthy`) is the test for that new
    behaviour.

    Construction is watched rather than imports, so this stays true when the
    wiring group (G4) imports the builder behind ``TBOT_WEBULL_CHAIN``."""
    from tbot.app import build
    from tbot.data import webull_chain
    from tbot.data.webull_chain import SOURCE_NAME as WEBULL_CHAIN_SOURCE_NAME
    from tbot.data.webull_quotes import WebullQuotes

    built: list[str] = []
    real_builder, real_reader = (webull_chain.WebullChainBuilder.__init__,
                                 WebullQuotes.__init__)

    def watch_builder(self, *a, **k):
        built.append("builder")
        real_builder(self, *a, **k)

    def watch_reader(self, *a, **k):
        built.append("reader")
        real_reader(self, *a, **k)

    monkeypatch.setattr(webull_chain.WebullChainBuilder, "__init__",
                        watch_builder)
    monkeypatch.setattr(WebullQuotes, "__init__", watch_reader)

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        names = [name for name, _fetch in app.dashboard.chain_router.fetchers]
    finally:
        app.close()
    assert built == [], f"an unarmed host constructed: {built}"
    assert names == [WEBULL_CHAIN_SOURCE_NAME], (
        f"an unarmed host's chain router asks {names}, not just the one "
        f"registered-unconditionally chain source design §3.1 requires")
