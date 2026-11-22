"""P3-1 (W3-PAGE, 21 Nov 2026): the class-wide guard. A server string drawn as markup fails the build.

`tests/test_dashboard_render.py::test_no_server_authored_string_reaches_innerhtml_unescaped` is a list of field
NAMES. A new field, a variable named `x`, a `whyList` value or a class attribute is not on it, and seven sinks went
unseen (`tests/test_p3_page_escaping.py` names each). This test does not look at names. It puts a hostile prefix on
EVERY string leaf of the fixture routes, lets the page's own `refresh()` draw every panel of the four tabs in node
(`currentTab` is null in the harness, so `want()` is true for every tab), and fails when an element holds the
hostile tag as a tag. The tag that is escaped (`&lt;img`) is counted too: a canary that the fixtures reach enough
panels, so an empty fixture cannot pass.

Limit, said plainly: a field that the fixtures do not carry is not tested. The fixtures are the old API's real
routes (`tests/fixtures/dashboard_api_pre_ui7.json`) and the mid-session overlay of `tests/ui7_routes.py`, which
covers the panels that draw trade rows, the Lab, the data checks, the source health table, the cycle table, the
Features table and the days table. A sink behind a payload that no fixture serves is covered only by its own test in
`tests/test_p3_page_escaping.py`.
"""
from __future__ import annotations

from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.ui7_routes import in_session_routes
from tests.ui7_support import position

HOSTILE = "<img src=x onerror=window.__pwned=1>"

# The fewest escaped copies of the hostile string that one refresh must put on the page. The first run drew 38
# elements that held it as text; 25 leaves room for a panel that is later cut without hiding an empty fixture.
CANARY_MIN_ELEMENTS = 25


def hostile(value):
    """The same JSON with the hostile tag in front of every string leaf. Keys are left alone: the page reads them."""
    if isinstance(value, str):
        return HOSTILE + value
    if isinstance(value, list):
        return [hostile(v) for v in value]
    if isinstance(value, dict):
        return {k: hostile(v) for k, v in value.items()}
    return value


def routes() -> dict:
    """The routes of the real-browser tab test (`routes_for_the_tabs`), built here so this file needs no browser."""
    r = in_session_routes()
    r.update({"/api/pnl": S.pnl(), "/api/trades": S.trades_payload(S.standard_trades()),
              "/api/drawdown": S.drawdown(), "/api/money_confidence": S.money_conf(),
              "/api/webull": S.webull_ok(), "/api/intraday": S.intraday(),
              "/api/positions": [position(), position("TSLA261002C00360000", mark=1.1)]})
    return r


def _drawn(tmp_path) -> dict:
    body = f"""__responses={js(hostile(routes()))};
await refresh();
await __settle();
const found={{}};
for (const id of Object.keys(__els)) {{
  const html=String(__els[id].innerHTML||"").toLowerCase();
  const asTag=(html.match(/<img src=x/g)||[]).length;
  const asText=(html.match(/&lt;img src=x/g)||[]).length;
  if (asTag||asText) found[id]={{tag:asTag, text:asText}};
}}
__out=found;"""
    return run_page(body, tmp_path=tmp_path)


def test_a_server_string_reached_the_page_as_markup(tmp_path):
    found = _drawn(tmp_path)
    as_tag = sorted(id_ for id_, n in found.items() if n["tag"])
    assert not as_tag, f"these elements hold a server string as markup: {as_tag}"


def test_the_hostile_run_reached_enough_panels_to_mean_something(tmp_path):
    """The canary: if the fixtures stopped reaching the panels, the test above would pass for the wrong reason."""
    found = _drawn(tmp_path)
    as_text = [id_ for id_, n in found.items() if n["text"]]
    assert len(as_text) >= CANARY_MIN_ELEMENTS, (len(as_text), sorted(as_text))
    for id_ in ("trades", "lab", "accnotes", "health", "cycles", "days", "features"):
        assert id_ in found, f"the hostile run no longer draws #{id_}, so the guard cannot see it"
