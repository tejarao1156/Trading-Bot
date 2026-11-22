"""P-4 (W2-PAGE, UIS-10, 21 Nov 2026): a refused chain read left the chip green and DEAD FEED could not fire.

On 20 Nov 22 of 389 session cycles (6%) had no chain read ("hot coverage 54% ... refusing the cycle rather than
shipping a partial book"): runs of one, twice two. The book is then at most about two minutes old, so the chip's
STALE rule (more than 300 s) never fired. The only trace was a red line in the cycle log.

The page counts them from the cycle list it already fetches: the engine writes `no chain snapshot this cycle:
nothing to open against` on a cycle with no snapshot (`Engine._why_not_opening`). The chip says "last read refused
(N of the last M)" and goes amber; the strip names it when more than 2 of the last 10 session cycles had none.

The map said to read `errors_1h` and `attempts_1h` from the served source health. They are not served
(`/api/health` has no such key) and they are LIFETIME totals whatever the name says (`ops/health.py`), so
"in the last hour" from them would be false. The cycle list is the served, windowed source; no `app.py` counter
was added.

Every cycle below is produced by the real engine and served by the real `/api/cycles` route.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from fastapi.testclient import TestClient

from tbot.broker.simulator import SimulatedBroker
from tbot.web.api import DashboardState, create_app
from tests.p21_exit_texts import ENGINE, source_texts
from tests.page_harness import js, run_page
from tests.test_exits_and_marks import _book, _engine, _snap
from tests.test_exits_that_could_not_go_out import AT, _q

PAGE = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"


def _served_cycles(pattern: str) -> list[dict]:
    """Real engine ticks, oldest first: "R" = no chain snapshot, "." = a read. Served by the real route,
    newest first, as the page receives them."""
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0})
    refused = _engine(_book(), None, broker=SimulatedBroker(clock=AT))
    for n, ch in enumerate(pattern):
        at = AT + dt.timedelta(minutes=n)
        if ch == "R":
            state.record_cycle(refused.tick(at))
        else:
            ok = _engine(_book(), _snap([_q(2.30)], at), broker=SimulatedBroker(clock=AT))
            state.record_cycle(ok.tick(at))
    rows = TestClient(create_app(state)).get("/api/cycles?limit=30").json()
    assert len(rows) == len(pattern)
    return rows


def _chip(tmp_path, cy, mk=None):
    mk = mk or {"available": True, "stale": False, "data_age_s": 70, "age_at_least_s": 70,
                "age_is_measured": True, "age_reason": "within the bot's own limit"}
    return run_page(f"""
const D={{st:{{market_open:true, run_state:"live", live:true}}, mk:{js(mk)}, cy:{js(cy)}, dd:{{available:true}},
         wb:{{halted:false}}, pos:[]}};
const cc=chainChip(D.mk), rf=refusedChainReads(D.cy, 30);
__out={{chain:cc, refused:rf, chip:chainChipWithRefusals(D.mk, D.cy)}};
""", tmp_path=tmp_path)


def _strip(tmp_path, cy, *, market_open=True):
    return run_page(f"""
const D={{st:{{market_open:{js(market_open)}, run_state:"live", live:true}}, dd:{{available:true}},
         wb:{{halted:false}}, mk:{{available:true, stale:false, data_age_s:70, age_at_least_s:70,
         age_is_measured:true, age_reason:"within the bot's own limit"}}, pos:[], cy:{js(cy)}}};
__out=globalAlerts(D).filter(a=>a.head==="CHAIN READS REFUSED").map(a=>({{head:a.head, cls:a.cls, text:a.text}}));
""", tmp_path=tmp_path)


# ========================================================= the mistake: a refused read left the chip green
def test_a_refused_chain_cycle_left_the_chip_green(tmp_path):
    cy = _served_cycles("." * 10 + "R" + "." * 4 + "R" + "." * 14)          # 30 cycles, 2 refused, newest read
    out = _chip(tmp_path, cy)
    assert out["refused"]["n"] == 2 and out["refused"]["m"] == 30, out["refused"]
    assert out["chain"]["cls"] == "live", "the premise: the chain chip alone is green"
    chip = out["chip"]
    assert chip["cls"] != "live", "a chain read refused 2 of the last 30 session cycles was drawn green"
    assert "2 of the last 30" in chip["text"], chip["text"]
    assert chip["text"].startswith(out["chain"]["text"]), "the chain's own age text is kept"


def test_a_chip_whose_newest_read_was_refused_said_so(tmp_path):
    cy = _served_cycles("." * 28 + "R" + "R")
    chip = _chip(tmp_path, cy)["chip"]
    assert "last read refused" in chip["text"] and "2 of the last 30" in chip["text"], chip["text"]


def test_a_chip_with_every_read_answered_was_changed(tmp_path):
    cy = _served_cycles("." * 12)
    out = _chip(tmp_path, cy)
    assert out["chip"] == out["chain"], "a clean run must leave the chain chip exactly as it was"


def test_the_chip_title_said_what_a_refused_cycle_costs(tmp_path):
    cy = _served_cycles("." * 5 + "R")
    title = _chip(tmp_path, cy)["chip"]["title"]
    stem = "no chain snapshot this cycle"
    assert stem in title or "nothing to open against" in title, title


# ================================================================ the strip
def test_a_run_of_refused_reads_raised_no_strip_item(tmp_path):
    cy = _served_cycles("." * 20 + "R" + "." + "R" + "." + "R" + "." * 4)       # 3 refused in the last 10
    items = _strip(tmp_path, cy)
    assert len(items) == 1, items
    assert items[0]["cls"] == "warn" and "3 of the last 10" in items[0]["text"], items
    assert "nothing to open against" in items[0]["text"], "the engine's own words are part of the item"


def test_two_refused_reads_in_ten_raised_the_strip(tmp_path):
    cy = _served_cycles("." * 20 + "R" + "." * 4 + "R" + "." * 4)
    assert _strip(tmp_path, cy) == [], "only MORE than 2 of the last 10 session cycles is a strip item"


def test_a_refused_read_counted_after_the_close_raised_the_strip(tmp_path):
    cy = _served_cycles("." * 20 + "R" * 5)
    assert _strip(tmp_path, cy, market_open=False) == [], "after the close the strip is not drawn"


def test_a_closed_market_cycle_was_counted_as_a_refused_read(tmp_path):
    """A cycle outside the session carries no chain read by design: it is not a refusal. The page counts only
    cycles whose own `market_open` is true."""
    cy = _served_cycles("." * 12)
    for row in cy[:4]:
        row["market_open"] = False
        row["errors"] = ["no chain snapshot this cycle: nothing to open against"]
    out = _chip(tmp_path, cy)
    assert out["refused"]["n"] == 0 and out["refused"]["m"] == 8, out["refused"]


def test_a_cycle_list_that_did_not_answer_changed_the_chip(tmp_path):
    out = _chip(tmp_path, None)
    assert out["chip"] == out["chain"] and out["refused"]["n"] == 0 and out["refused"]["m"] == 0
    assert _strip(tmp_path, None) == []


def test_an_engine_text_in_the_refused_item_was_drawn_as_markup(tmp_path):
    cy = _served_cycles("." * 4 + "RRR")
    for row in cy:
        row["errors"] = [e.replace("nothing to open against", "<img src=x onerror=alert(1)>") for e in row["errors"]]
    html = run_page(f"""
const D={{st:{{market_open:true, run_state:"live", live:true}}, dd:{{available:true}}, wb:{{halted:false}},
         mk:{{available:true, stale:false, data_age_s:70, age_at_least_s:70, age_is_measured:true,
         age_reason:"x"}}, pos:[], cy:{js(cy)}}};
stripItems=globalAlerts(D); stripWatch=null; paintStrip();
__out=__els["gstrip"].innerHTML;
""", tmp_path=tmp_path)
    assert "<img" not in html


# ====================================================== the page's stem is the engine's
def test_the_page_matched_a_chain_refusal_the_engine_no_longer_writes():
    page = PAGE.read_text(encoding="utf-8")
    m = re.search(r'const REFUSED_CHAIN_READ_STEM="([^"]+)"', page)
    assert m, "the page has no REFUSED_CHAIN_READ_STEM"
    assert any(t.startswith(m.group(1)) for t in source_texts(ENGINE)), \
        f"engine.py no longer writes {m.group(1)!r}"


def test_the_refused_read_code_added_a_control():
    page = PAGE.read_text(encoding="utf-8")
    block = re.search(r"const REFUSED_CHAIN_READ_STEM=.*?function chainChipWithRefusals\(.*?\n}\n", page, re.S)
    assert block, "the refused-read code was not found"
    for forbidden in ("<button", "<form", "<input", "method:", "body:", "headers:", "fetch("):
        assert forbidden not in block.group(0), forbidden
