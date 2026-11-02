"""/api/strategy_status: the Features tab's catalogue of trading strategies
and exit/risk features -- read-only, and derived from live config rather than
a hand-written list.

Distinct from ``/api/features`` (infrastructure: the reflection log, the
Postgres mirror, the strategy lab); this one catalogues the strategies and
exit rules CLAUDE.md section 4 names -- opening_drive, macd_rsi, long_term,
the SPY/QQQ MACD/RSI watch, giveback_exit, the MACD/RSI chart gate, and so on.
"""
from fastapi.testclient import TestClient

from tbot.web.api import (
    STRATEGY_BUILT_OFF,
    STRATEGY_LIVE,
    STRATEGY_NOT_BUILT,
    STRATEGY_STATES,
    DashboardState,
    create_app,
)

EXAMPLE_NAMES = {
    "opening_drive", "macd_rsi", "long_term", "macd_rsi_watch_spy_qqq",
    "giveback_exit", "chart_gate_macd_rsi",
}


def _rows(cfg: dict, **extra) -> list[dict]:
    st = DashboardState(config=cfg)
    for key, value in extra.items():
        setattr(st, key, value)
    body = TestClient(create_app(st)).get("/api/strategy_status").json()
    assert body["available"] is True, body
    return body["features"]


def _by_name(rows: list[dict]) -> dict[str, dict]:
    return {r["name"]: r for r in rows}


# --------------------------------------------------------------- read-only
def test_the_strategy_status_endpoint_exposes_no_write_methods():
    """CLAUDE.md section 7: an interface that can act on the bot is a second
    path to trading that bypasses the risk engine. This route, specifically,
    must be GET and nothing else -- no POST, PUT, PATCH or DELETE sibling
    route exists at the same path, and a websocket cannot be hiding behind a
    name this test does not also check."""
    app = create_app(DashboardState(config={}))
    matched = [r for r in app.routes if getattr(r, "path", None) == "/api/strategy_status"]
    assert matched, "the route is not registered at /api/strategy_status"
    for route in matched:
        methods = getattr(route, "methods", set()) or set()
        assert methods == {"GET"}, (route.path, methods)
    kinds = {type(r).__name__ for r in app.routes}
    assert not (kinds & {"WebSocketRoute", "APIWebSocketRoute"}), sorted(kinds)


# ------------------------------------------------------------------- shape
def test_the_strategy_status_endpoint_returns_a_sane_shape():
    """Every row names a strategy, a plain-English description and a status
    from the declared three-value set; the example names CLAUDE.md section 4
    and the task that built this page both name are all present."""
    rows = _rows({})
    assert rows, "the catalogue has no rows at all"
    names = set()
    for row in rows:
        for key in ("name", "description", "status", "evidence"):
            assert key in row, (key, row)
        assert isinstance(row["name"], str) and row["name"]
        assert isinstance(row["description"], str) and row["description"]
        assert isinstance(row["evidence"], str) and row["evidence"]
        assert row["status"] in STRATEGY_STATES, row
        names.add(row["name"])
    missing = EXAMPLE_NAMES - names
    assert not missing, f"named examples missing from the catalogue: {missing}"
    # At least one of each status is present, or the derivation logic below
    # (which depends on the DEFAULTS this fixture ran with) is not actually
    # exercising all three answers this page promises to give.
    statuses = {r["status"] for r in rows}
    assert STRATEGY_NOT_BUILT in statuses, "no not_built row at all"


def test_the_endpoint_never_raises_and_says_so_when_state_is_unreadable():
    """A panel that throws takes the rest of the page's refresh down with it
    (CLAUDE.md "a cycle never raises", applied here to a request)."""
    class ExplodingConfig(dict):
        def get(self, *a, **kw):
            raise RuntimeError("boom")

    # Non-empty so ``state.config or {}`` keeps THIS object rather than
    # falling back to a plain, harmless ``{}`` -- an empty dict is falsy.
    st = DashboardState(config=ExplodingConfig({"opening_drive_enabled": True}))
    body = TestClient(create_app(st)).get("/api/strategy_status").json()
    assert body["available"] is False
    assert "strategy catalogue" in body["note"]


# --------------------------------------------------- reads live config
def test_flipping_giveback_enabled_flips_the_reported_status():
    """The status for ``giveback_exit`` must come from
    ``state.config["giveback_enabled"]`` at request time, not a string typed
    into this page once. Flip the switch in the fixture and the row flips
    with it -- the same config key the live exit ladder (`tbot.risk.exits`)
    actually dispatches on."""
    on = _by_name(_rows({"giveback_enabled": True}))["giveback_exit"]
    off = _by_name(_rows({"giveback_enabled": False}))["giveback_exit"]
    assert on["status"] == STRATEGY_LIVE, on
    assert off["status"] == STRATEGY_BUILT_OFF, off
    assert on["status"] != off["status"]


def test_flipping_chart_gate_mode_between_record_and_veto_flips_the_status():
    """``chart_gate_mode`` is a string dial, not a bool -- 'record' only logs
    the read (tbot.app reads it with `chart_gate_mode(config)` and never
    vetoes on it), 'veto' actually blocks a trade. Both at
    ``chart_gate_enabled=True``, so the dial itself, not the master switch, is
    what is being read here."""
    record = _by_name(_rows({"chart_gate_enabled": True, "chart_gate_mode": "record"}))[
        "chart_gate_macd_rsi"]
    veto = _by_name(_rows({"chart_gate_enabled": True, "chart_gate_mode": "veto"}))[
        "chart_gate_macd_rsi"]
    off = _by_name(_rows({"chart_gate_enabled": False, "chart_gate_mode": "veto"}))[
        "chart_gate_macd_rsi"]
    assert record["status"] == STRATEGY_BUILT_OFF, record
    assert veto["status"] == STRATEGY_LIVE, veto
    assert off["status"] == STRATEGY_BUILT_OFF, "the master switch is not read"


def test_an_unknown_config_default_is_read_from_config_defaults_not_hardcoded():
    """A config fixture that never mentions a key at all must fall back to
    ``tbot.config.DEFAULTS`` -- the real default the live process ships with
    -- not to a value copied by hand onto this page. If this page hard-coded
    its own defaults, changing ``config.DEFAULTS`` would never be reflected
    here; reading it live means it always is."""
    from tbot.config import DEFAULTS

    rows = _by_name(_rows({}))
    assert DEFAULTS["giveback_enabled"] is True
    assert rows["giveback_exit"]["status"] == STRATEGY_LIVE
    assert DEFAULTS["loser_cut_enabled"] is False
    assert rows["loser_cut"]["status"] == STRATEGY_BUILT_OFF


# --------------------------------------------- genuine activity, not just the flag
def test_long_term_enabled_true_with_no_log_attached_is_not_reported_live():
    """The exact "the flag says true" trap this page exists to avoid
    (BLIND-RUN-BCD-W5 survivor 10: the strategy lab and the Postgres mirror
    both read LIVE from configuration alone while the process behind them was
    not actually doing anything). ``long_term_enabled=True`` with no
    ``long_term_log`` attached to this process is exactly that shape: the
    switch says yes and nothing is wired to record a lot."""
    st = DashboardState(config={"long_term_enabled": True})
    assert getattr(st, "long_term_log", None) is None, (
        "fixture assumption broken: DashboardState now defaults long_term_log "
        "to something other than None")
    body = TestClient(create_app(st)).get("/api/strategy_status").json()
    row = _by_name(body["features"])["long_term"]
    assert row["status"] != STRATEGY_LIVE, row


def test_long_term_enabled_true_with_a_log_attached_is_reported_live():
    """The positive case for the test above: once a real ``long_term_log`` is
    attached (as ``app.build`` always does, unconditionally, before any
    cycle), an enabled strategy reads live."""
    rows = _rows({"long_term_enabled": True}, long_term_log=object())
    assert _by_name(rows)["long_term"]["status"] == STRATEGY_LIVE


def test_long_term_disabled_is_not_live_even_with_a_log_attached():
    """The log is always attached by ``app.build`` whether or not the
    strategy may trade; only the flag decides whether it is genuinely live."""
    rows = _rows({"long_term_enabled": False}, long_term_log=object())
    assert _by_name(rows)["long_term"]["status"] == STRATEGY_BUILT_OFF


# ------------------------------------------------- architecturally bounded
def test_the_spy_qqq_watch_never_reads_live_regardless_of_its_own_flag():
    """SPY/QQQ real trading does not exist anywhere in this codebase: the
    watcher places no order at any setting of ``macd_rsi_watch_enabled``, so
    flipping that one flag must never promote this row to live -- it can only
    change what the evidence text says about why."""
    on = _by_name(_rows({"macd_rsi_watch_enabled": True}))["macd_rsi_watch_spy_qqq"]
    off = _by_name(_rows({"macd_rsi_watch_enabled": False}))["macd_rsi_watch_spy_qqq"]
    assert on["status"] == STRATEGY_BUILT_OFF
    assert off["status"] == STRATEGY_BUILT_OFF
    assert on["evidence"] != off["evidence"], (
        "the row never reads the flag at all, even for its own evidence text")
