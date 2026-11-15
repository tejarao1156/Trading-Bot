"""The Apply/Reject endpoint handlers can only forward an already-computed proposal value,
never construct or receive one of their own (LLM-CONSOLE Feature 7, 14 Nov 2026) -- mirrors
the structural proof `tests/test_param_council_cannot_originate_a_value.py` already runs for
the model-facing reply type, adapted for an HTTP route rather than a dataclass: introspected
via `inspect.signature` (never hand-read from the source), plus a source-text scan for the
banned settings-write SQL this module must never contain directly (it writes only through
the injected `apply_row`, exactly as `tbot.shadow_learning.learning.shadow_auto_promotion`
does).
"""
from __future__ import annotations

import inspect
import pathlib

from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"

BANNED_SQL = (
    "UPDATE settings", "INSERT INTO settings", "DELETE FROM settings",
    "UPDATE bot_config", "INSERT INTO bot_config",
)


def _routes_by_path(app):
    return {getattr(r, "path", ""): r for r in app.routes}


def test_the_apply_and_dismiss_routes_take_no_numeric_parameter(tmp_path):
    """The only path parameter either route accepts is `key` (a string, the proposal's own
    identity) -- never a value, a quantity, or anything a client could use to supply a
    number directly. FastAPI resolves the handler's own Python signature against the path
    template, so introspecting that signature is introspecting what the route can actually
    receive, not what its docstring claims."""
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    try:
        app = create_app(DashboardState(conn=conn))
        routes = _routes_by_path(app)
        for path in ("/api/long_term/council_proposals/{key}/apply",
                    "/api/long_term/council_proposals/{key}/dismiss"):
            route = routes[path]
            sig = inspect.signature(route.endpoint)
            assert list(sig.parameters) == ["key"], (path, list(sig.parameters))
            # `api.py` has `from __future__ import annotations`, so annotations are
            # unevaluated strings at runtime -- compared as text, not as the type object.
            assert sig.parameters["key"].annotation == "str"
    finally:
        conn.close()


def test_the_endpoint_module_never_writes_settings_sql_for_this_feature():
    """`_resolve_long_term_proposal` (the shared handler body) must contain no literal
    settings-write SQL of its own -- every real write happens inside `apply_tuned_row`,
    called through the injected closure, never duplicated here."""
    text = (SRC / "web" / "api.py").read_text()
    start = text.index("def _resolve_long_term_proposal(")
    end = text.index("\ndef ", start + 1)
    body = text[start:end]
    offenders = [sql for sql in BANNED_SQL if sql in body]
    assert not offenders, offenders


def test_the_resolution_module_never_writes_settings_sql_of_its_own():
    """`long_term_proposal_resolution.py` may write only to `long_term_proposal_resolution`
    (its own audit table) and, through `tier_promotion.bump_parameter_version`, to
    `strategy_parameter_version` -- never a literal settings-table write; that write path
    stays exactly one place (`tbot.storage.config_sync.apply_tuned_row`, called only through
    the injected `apply_row`, never imported directly -- see the sibling import-boundary
    test `test_long_term_proposal_resolution_cannot_reach_the_live_desk.py`)."""
    text = (SRC / "learning" / "long_term_proposal_resolution.py").read_text()
    offenders = [sql for sql in BANNED_SQL if sql in text]
    assert not offenders, offenders
