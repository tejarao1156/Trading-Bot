"""Four market-context panels never said they are not the bot's trades (UI-7, DASH-7).

Put/call balance, the week table, the expiry table and the every-contract table
are the option CHAIN's figures. Nothing on them said so, "This week" labelled
three different things, "forward" also named the "book carried forward" chip, and
`/api/contracts` carried no age at all -- its tag printed only a date.

UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the Market tab's
contract-table/gamma detail along with the tab itself (only "open positions" survives,
folded into Paper Trading) -- the four `cap-pc`/`cap-week`/`cap-fwd`/`cap-fwdc` captions, and
the week/forward/forward_contracts tables they sat over, are gone from the page. `ctxCaption`,
the function that drew every one of them, is left defined (its own `extra` text per caller is
reconstructed below, matching the `draw("cap-X", ...)` call sites that used to wire it in) and
is exercised directly here rather than through a `refresh()` that no longer draws into it.
"""
import re

import pytest
from fastapi.testclient import TestClient

from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, script_code
from tests.ui7_support import now_et

CAPTIONS = ("cap-pc", "cap-week", "cap-fwd", "cap-fwdc")

# The `extra` text each of the four call sites passed `ctxCaption`, reconstructed from the
# wiring UI-8 step 1 removed (`dr("market", "cap-X", ()=>ctxCaption("cap-X", ct, ...))`).
EXTRA = {
    "cap-pc": '"By traded volume."',
    "cap-week": ('(ct&&ct.available?`The ${(ct.week||[]).length} busiest contracts expiring '
                 'within 7 days, within 10% of the price; "Bot would buy?" is how close the '
                 'bot is to buying each.`:"")'),
    "cap-fwd": ('(ct&&ct.available?`One row per expiry date; "Busiest you can buy" is the '
               'most traded contract at that date within the ${money(((ct.limits||{}).cap))} '
               'cost cap.`:"")'),
    "cap-fwdc": '"Every contract with volume within 12% of the price, up to 120 rows."',
}


def _contracts(**extra) -> dict:
    return {"available": True, "spot": 351.11, "asof": "2026-09-28",
            "limits": {"cap": 197.26}, "week": [], "forward": [],
            "forward_contracts": [], "summary": None,
            "snapshot_ts": now_et(minutes=36), "data_age_s": 900.0,
            "age_at_least_s": 2160.0, "age_is_measured": False, "stale": False,
            **extra}


def _caption(tmp_path, cap: str, ct: dict | None) -> dict:
    """Call the real `ctxCaption` directly for one of the four ex-captions, and read back
    the text and class it set (the synthetic DOM creates the id fresh; it no longer exists
    on the real page, which is exactly what this file's other assertions prove)."""
    out = run_page(f"""
      const ct={js(ct)};
      ctxCaption({js(cap)}, ct, {EXTRA[cap]});
      __out={{text:__els[{js(cap)}].textContent, cls:__els[{js(cap)}].className}};
    """, tmp_path=tmp_path)
    return out


def test_context_panels_are_cut_and_their_old_names_stay_gone():
    html = re.sub(r"<!--.*?-->", "", INDEX.read_text(encoding="utf-8"), flags=re.S)
    for cap in CAPTIONS:
        assert f'id="{cap}"' not in html, f"#{cap}'s markup should be gone with the Market tab"
    for old in ("week", "forward", "fwdcontracts"):
        assert f'id="{old}"' not in html, f"the cut {old} table's markup should be gone"
    # The function that drew every one of them is left defined, with its own guarding text,
    # even though nothing on the page calls it any more.
    assert "function ctxCaption(" in html
    assert "not the bot's trades" in html
    # The old names stayed gone (unrelated to the Market-tab cut; c-view's wording, still live).
    assert "book carried forward" not in html and "two cycles on this page" not in \
        script_code().replace("//", "")
    assert "This week's contracts" not in html


def test_ctx_caption_says_it_is_not_the_bots_trades(tmp_path):
    ct = _contracts()
    for cap in CAPTIONS:
        out = _caption(tmp_path, cap, ct)
        assert "not the bot's trades" in out["text"], cap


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
    out = _caption(tmp_path, "cap-week", _contracts())
    assert "at least 36 min old" in out["text"]
    assert "Chain as of" in out["text"]


def test_a_context_caption_stayed_calm_over_a_stale_chain(tmp_path):
    fresh = _caption(tmp_path, "cap-pc", _contracts(stale=False))
    stale = _caption(tmp_path, "cap-pc", _contracts(stale=True))
    assert "warn" not in fresh["cls"] and "warn" in stale["cls"]


def test_an_old_process_without_the_age_fields_says_so_rather_than_guessing(tmp_path):
    old = {k: v for k, v in _contracts().items()
           if k not in ("snapshot_ts", "data_age_s", "age_at_least_s",
                        "age_is_measured", "stale")}
    out = _caption(tmp_path, "cap-fwd", old)
    assert "not served by this process yet" in out["text"]
    assert "$197.26 cost cap" in out["text"], "the cap is a served value, printed with cents"


def test_a_dead_contracts_read_leaves_the_caption_saying_so(tmp_path):
    out = _caption(tmp_path, "cap-week", None)
    assert out["text"] == "Market context from the option chain — not the bot's trades."
