"""CADENCE-GUARD: the served page must draw the banner, on every tab, from the first read.

**The mistake this prevents.** A field the API serves and the page never draws is
the repository's recurring defect ("built, tested and never called"). The
``cadence`` object is worth nothing to an operator who is reading a header that
says ``live``. These tests run the SERVED script in node against the fake DOM
(``tests/page_harness.py``) and read back what it drew, with the payload built by
the real ``CadenceMonitor`` -- so a rename on either side fails here.

What the page must do: a red HOST ASLEEP strip item carrying the server's own
sentence (never a second implementation of the decision), an amber LOOP LATE, an
amber MISSED CYCLES for a gap already closed today, an amber CADENCE UNKNOWN when
the server could not say, a header chip that reads ``asleep`` (not ``live``) over
a fresh heartbeat -- and nothing at all in a healthy session. Never "BOT NOT
RUNNING" for the asleep case: the loop is turning again, it just was not.
"""
import datetime as dt
import re
from pathlib import Path

from fastapi.testclient import TestClient

from tbot.ops.cadence import CadenceMonitor
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app
from tests import ui3_support as S
from tests._cadence_support import TEN_AM, fixed_power
from tests._host_sleep_support import FakeHost
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX
from tests.ui7_support import status

TABS = ("home", "trades", "graphs", "news", "market", "learning", "system")
CONFIG = {"symbol": "TSLA", "capital": 5000.0, "dry_run": True, "cycle_seconds": 60}


def _payload(*, sleep_min=None, run_more=0, power="battery", lid="open", silent=False):
    """``/api/status`` as the real route serves it, over a monitor in a given state."""
    host = FakeHost(TEN_AM)
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power(power, lid=lid))
    for i in range(5):
        mon.observe(host()[0])
        if i < 4:
            host.run(60.0)
    if sleep_min is not None:
        host.sleep(sleep_min * 60.0, awake_s=1.0)
        if not silent:
            mon.observe(host()[0])
    for _ in range(run_more):
        host.run(60.0)
        mon.observe(host()[0])
    state = DashboardState(config=dict(CONFIG), portfolio=Portfolio(starting_cash=5000.0))
    state.cadence = mon
    state.last_heartbeat = dt.datetime.now(dt.UTC)
    body = TestClient(create_app(state)).get("/api/status").json()
    # The route's own `view`, session and level are not what is under test; the
    # page's canned status supplies them so nothing else is lit.
    return {**status(), "live": body["live"], "run_state": body["run_state"],
            "cadence": body["cadence"]}


def go(tmp_path, st, body, *, pre=""):
    routes = S.routes(**{"/api/status": st})
    return run_page(f"__responses={js(routes)};\n{pre}\nawait refresh();\n{body}",
                    tmp_path=tmp_path)


STRIP = "__out=[__els.gstrip.hidden, __els.gstrip.innerHTML];"
CHIP = "__out=[__els['c-live'].textContent, __els['c-live'].className];"


def test_the_cadence_banner_never_drew(tmp_path):
    """A host that slept 41 minutes and ran one cycle on waking: the strip is lit on
    every tab with the server's sentence, and the header does not say live."""
    st = _payload(sleep_min=41)
    assert st["live"] is False and st["cadence"]["state"] == "asleep"
    for tab in TABS:
        hidden, html = go(tmp_path, st, STRIP, pre=f"window.location={{hash:'#{tab}'}}; applyTab();")
        assert hidden is False, f"no banner on the {tab} tab"
        assert "HOST ASLEEP" in html, tab
        assert "ran again at 10:45 ET after 41 minutes with no cycle" in html, html
        assert "not watched in that time" in html
        assert "BOT NOT RUNNING" not in html, "the loop is turning again; that would be false"
    text, cls = go(tmp_path, st, CHIP)
    # Layout C, step 7 (26 Nov 2026, his answer 7: "Plain words on the main view: yes"): "asleep (the machine slept)", red; was "asleep".
    assert text.startswith("asleep") and "dead" in cls, (text, cls)


def test_a_page_served_by_a_stalled_loop_draws_the_banner_on_the_first_read(tmp_path):
    """The first ``refresh()`` the page ever makes, against a loop that is silent."""
    st = _payload(sleep_min=41, silent=True)
    hidden, html = go(tmp_path, st, STRIP)
    assert hidden is False and "HOST ASLEEP" in html
    assert "has not run a cycle for 41 minutes; it is not watching the market or any position" in html


def test_the_battery_sentence_reaches_the_banner(tmp_path):
    st = _payload(sleep_min=41, power="battery")
    _, html = go(tmp_path, st, STRIP)
    assert "on battery: a closed lid will put this Mac to sleep (87%)" in html
    _, ac = go(tmp_path, _payload(sleep_min=41, power="ac"), STRIP)
    assert "on battery" not in ac
    _, closed = go(tmp_path, _payload(sleep_min=41, power="ac", lid="closed"), STRIP)
    assert "the lid is closed" in closed


def test_a_late_loop_is_amber_and_still_live(tmp_path):
    host = FakeHost(TEN_AM)
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power("ac"))
    mon.observe(host()[0])
    host.run(100.0)
    mon.observe(host()[0])
    st = {**status(), "live": True, "run_state": "live", "cadence": mon.snapshot().as_json()}
    assert st["cadence"]["state"] == "late"
    hidden, html = go(tmp_path, st, STRIP)
    assert hidden is False and "LOOP LATE" in html and "HOST ASLEEP" not in html
    text, cls = go(tmp_path, st, CHIP)
    # step 7: the status chip says "running late · paper money · trading: normal" (was "live · late"); still amber
    assert text.startswith("running late") and "warn" in cls and "live" not in cls.split(), (text, cls)


def test_a_gap_closed_earlier_today_stays_on_the_page_after_the_loop_is_back(tmp_path):
    st = _payload(sleep_min=41, run_more=4)
    assert st["cadence"]["state"] == "ok" and st["live"] is True
    hidden, html = go(tmp_path, st, STRIP)
    assert hidden is False and "MISSED CYCLES" in html
    assert "exits and entries were not evaluated in that time" in html
    text, _ = go(tmp_path, st, CHIP)
    assert text.startswith("running") and "late" not in text, text           # step 7: "running · ...", was "live"


def test_a_healthy_session_lights_nothing(tmp_path):
    host = FakeHost(TEN_AM)
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power("battery"))
    for _ in range(8):
        mon.observe(host()[0])
        host.run(60.0)
    st = {**status(), "cadence": mon.snapshot().as_json()}
    assert st["cadence"]["state"] == "ok"
    hidden, html = go(tmp_path, st, STRIP)
    assert hidden is True and html == "", "the strip is lit with nothing wrong"


def test_an_answer_the_server_could_not_give_is_amber_never_calm(tmp_path):
    st = {**status(), "cadence": {"state": "unknown", "message": "the cadence could not be read",
                                  "last_gap": None}}
    hidden, html = go(tmp_path, st, STRIP)
    assert hidden is False and "CADENCE UNKNOWN" in html and "could not be read" in html


def test_an_asleep_run_state_with_no_cadence_object_is_still_not_calm(tmp_path):
    """An older server, or a state with no monitor: ``run_state`` alone says asleep."""
    st = {**status(), "live": False, "run_state": "asleep"}
    hidden, html = go(tmp_path, st, STRIP)
    assert hidden is False and "HOST ASLEEP" in html and "BOT NOT RUNNING" not in html


def test_a_status_with_no_cadence_field_draws_what_it_always_drew(tmp_path):
    hidden, html = go(tmp_path, status(), STRIP)
    assert hidden is True and html == ""
    stale = {**status(), "live": False, "run_state": "stale", "heartbeat_age_s": 240}
    _, html = go(tmp_path, stale, STRIP)
    assert "BOT NOT RUNNING" in html


def test_the_sentence_is_escaped_not_parsed_as_markup(tmp_path):
    st = _payload(sleep_min=41)
    st["cadence"]["message"] = "<img src=x onerror=alert(1)> the bot stopped"
    _, html = go(tmp_path, st, STRIP)
    assert "<img" not in html and "&lt;img" in html


def test_the_page_reads_every_field_the_banner_depends_on():
    """The static half: the served page names the fields the route serves."""
    page = Path(INDEX).read_text(encoding="utf-8")
    for needle in ("st.cadence", "cad.state", "cad.message", "last_gap", "run_state",
                   "HOST ASLEEP", "LOOP LATE", "MISSED CYCLES"):
        assert needle in page, f"the page no longer reads {needle}"
    assert re.search(r'rsx===?"asleep"', page)
