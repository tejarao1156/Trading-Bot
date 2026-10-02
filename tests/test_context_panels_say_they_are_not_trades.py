"""Four market-context panels never said they are not the bot's trades (UI-7, DASH-7).

Put/call balance, the week table, the expiry table and the every-contract table
are the option CHAIN's figures. Nothing on them said so, "This week" labelled
three different things, "forward" also named the "book carried forward" chip, and
`/api/contracts` carried no age at all -- its tag printed only a date.
"""
import re

import pytest
from fastapi.testclient import TestClient

from tbot.web.api import DashboardState, create_app
from tests.page_harness import run_page
from tests.test_dashboard_render import INDEX, script_code
from tests.ui7_support import market, now_et, run, status

CAPTIONS = ("cap-pc", "cap-week", "cap-fwd", "cap-fwdc")


def _contracts(**extra) -> dict:
    return {"available": True, "spot": 351.11, "asof": "2026-09-28",
            "limits": {"cap": 197.26}, "week": [], "forward": [],
            "forward_contracts": [], "summary": None,
            "snapshot_ts": now_et(minutes=36), "data_age_s": 900.0,
            "age_at_least_s": 2160.0, "age_is_measured": False, "stale": False,
            **extra}


def test_context_panels_say_they_are_not_trades(tmp_path):
    html = re.sub(r"<!--.*?-->", "", INDEX.read_text(encoding="utf-8"), flags=re.S)
    main = html.split('<main class="content">', 1)[1]   # UI-3: <main> now holds the tab panes
    for cap in CAPTIONS:
        section = main.rsplit("<section", 1)[0]
        at = main.index(f'id="{cap}"')
        start = main.rfind("<section", 0, at)
        end = main.index("</section>", at)
        assert "not the bot's trades" in main[start:end], (
            f"#{cap}'s section does not say it is market context")
        del section
    # ...and after the page has drawn them, with the chain's age.
    routes = {"/api/status": status(), "/api/contracts": _contracts()}
    out = run(tmp_path, routes, "{" + ",".join(
        f"{c.replace('-', '_')}:__els['{c}'].textContent" for c in CAPTIONS) + "}")
    for cap in CAPTIONS:
        assert "not the bot's trades" in out[cap.replace("-", "_")], cap

    # The old names are gone, and a box is titled "Next 7 days" exactly once.
    assert "book carried forward" not in html and "two cycles on this page" not in \
        script_code().replace("//", "")
    assert "This week's contracts" not in html
    assert script_code().count('"Next 7 days"') == 1
    for new in ("Busiest contracts, next 7 days", "By expiry date, next 65 days",
                "Every traded contract, next 65 days", "Bot would buy?", "Days left",
                "Volume &divide; open interest", "Gamma ($M per 1%)"):
        assert new in html, new
    assert '"8 to 65 days"' in script_code()


def test_the_view_chip_uses_the_plain_words(tmp_path):
    out = run_page("""
renderViewChip({parts_agree:true, snapshot_is_current:false});
const a=__els['c-view'].textContent;
renderViewChip({parts_agree:false, disagreement:"x"});
__out=[a, __els['c-view'].textContent];""", tmp_path=tmp_path)
    assert out == ["prices not refreshed", "two checks on this page"]


def test_a_context_panel_gave_a_date_but_not_its_chains_age(tmp_path, snapshot):
    # The API half: the age fields are served, computed off the SAME snapshot the
    # tables are built from.
    st = DashboardState(config={"symbol": "TSLA", "capital": 5000.0,
                                "max_position_fraction": 0.25,
                                "max_cost_per_contract": 150,
                                "max_chain_staleness_s": 1200}, snapshot=snapshot)
    body = TestClient(create_app(st)).get("/api/contracts").json()
    for key in ("snapshot_ts", "data_age_s", "age_at_least_s", "age_is_measured",
                "stale"):
        assert key in body, f"/api/contracts does not serve {key}"
    mk = TestClient(create_app(st)).get("/api/market").json()
    assert body["snapshot_ts"] == mk["snapshot_ts"]
    # Two requests a moment apart: the same figure, not the same microsecond.
    assert body["age_at_least_s"] == pytest.approx(mk["age_at_least_s"], abs=30)
    assert body["stale"] == mk["stale"]
    # The page half: the caption says how old, in words.
    out = run(tmp_path, {"/api/status": status(), "/api/contracts": _contracts()},
              "__els['cap-week'].textContent")
    assert "at least 36 min old" in out
    assert "Chain as of" in out


def test_a_context_caption_stayed_calm_over_a_stale_chain(tmp_path):
    fresh = run(tmp_path, {"/api/status": status(),
                           "/api/contracts": _contracts(stale=False)},
                "__els['cap-pc'].className")
    stale = run(tmp_path, {"/api/status": status(),
                           "/api/contracts": _contracts(stale=True)},
                "__els['cap-pc'].className")
    assert "warn" not in fresh and "warn" in stale


def test_an_old_process_without_the_age_fields_says_so_rather_than_guessing(tmp_path):
    old = {k: v for k, v in _contracts().items()
           if k not in ("snapshot_ts", "data_age_s", "age_at_least_s",
                        "age_is_measured", "stale")}
    out = run(tmp_path, {"/api/status": status(), "/api/contracts": old},
              "__els['cap-fwd'].textContent")
    assert "not served by this process yet" in out
    assert "$197.26 cost cap" in out, "the cap is a served value, printed with cents"


def test_a_dead_contracts_read_does_not_leave_a_calm_caption_over_a_cleared_panel(
        tmp_path):
    out = run(tmp_path, {"/api/status": status(), "/api/market": market()},
              "{t:__els['t-week'].textContent, w:__els['week'].innerHTML}")
    assert out["t"] == "no reading" and "did not answer" in out["w"]
