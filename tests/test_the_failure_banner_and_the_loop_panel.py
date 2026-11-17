"""LEARNING-LOOP T3.5: the failure banner on every tab and the "virtual replay, not paper" panel.

These run the SERVED script in node against the fake DOM (``tests/page_harness.py``), with the
viewer's zone set to Tokyo on purpose, and read back what it drew. The canned ``/api/rule_loop``
and ``/api/status`` payloads follow the wave-3 contract's schema (``tests/rule_loop_support.py``).

Each test is named after the mistake it prevents:

* the banner showed on one tab and not on the others;
* a hand pause, a failure check and a risk halt all read the same, so the operator could not
  tell which one stood (the plan wants three texts, one per cause);
* a pause whose setting was never written still said "No new trades";
* the banner grew a control (the page-wide lock has to pass unchanged);
* a hand pause showed only after a restart (the page read the boot copy of the tier);
* a stale or missing report looked like a healthy one;
* a null net showed as zero;
* the new route had no reader in the page.
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

import pytest

from tests import rule_loop_support as RL
from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.test_no_control_exists_anywhere_on_the_page import PAGE, violations
from tests.ui7_support import status

TABS = ("paper", "shadow", "llm-council", "data")
STRIP = "__out=[__els.gstrip.hidden, __els.gstrip.innerHTML];"
TIERS_ACT = {"opening_drive": "paper", "macd_rsi": "paper", "signal_desk": "paper",
             "long_term": "paper"}
SCOPE = ("No new long_term paper trades; shadow and replay tests continue. "
         "Open trades keep their exits.")
RESUME = "python -m tbot.storage.config_sync --set long_term_mode='\"act\"'"


def go(tmp_path, routes, body=STRIP, *, tab=None):
    pre = f"window.location={{hash:'#{tab}'}}; applyTab();" if tab else ""
    return run_page(f"__responses={js(routes)};\n{pre}\nawait refresh();\n{body}", tmp_path=tmp_path)


def with_tier(strategy_tier: str, **extra):
    """``/api/status`` carrying the tier the last cycle read for ``long_term``."""
    base = status()
    tiers = {**base["strategy_tiers"]["tiers"], "long_term": strategy_tier}
    return {**base, "strategy_tiers": {**base["strategy_tiers"], "tiers": tiers, **extra}}


def hand_pause():
    return S.routes(**{"/api/status": with_tier("shadow",
                                                since={"long_term": "2026-11-17T19:12:00+00:00"})})


def failure_check(**over):
    """The automatic pause recorded and written, the tier shadow, as T5.6 will leave them."""
    rec = RL.pause_record(**over)
    return S.routes(**{"/api/status": with_tier("shadow"),
                       "/api/rule_loop": RL.served(RL.report("2026-10-01"), pause=rec)})


def streak_halt():
    dd = S.drawdown()
    streak = {**dd["consecutive_losses"], "armed": True, "latched": True, "days": [1, 2],
              "required": 2, "armed_at": "2026-11-17T21:05:00+00:00",
              "clear_command": "python -m tbot.risk.streak clear"}
    return S.routes(**{"/api/drawdown": {**dd, "consecutive_losses": streak}})


CAUSES = {
    "Paused by you": hand_pause,
    "Failure check fired": failure_check,
    "Risk halt — not evidence the strategy failed": streak_halt,
}


# ---------------------------------------------------------------- the banner, on every tab
@pytest.mark.parametrize("head", sorted(CAUSES))
def test_the_banner_did_not_show_on_every_tab(tmp_path, head):
    """Each of the three causes is lit on all four tabs, loaded ON that tab, as a large (big)
    red item. A strip only the Paper pane wrote would be missing on the others."""
    routes = CAUSES[head]()
    for tab in TABS:
        hidden, html = go(tmp_path, routes, tab=tab)
        assert hidden is False, f"no banner for {head!r} on the {tab} tab"
        assert head in html, f"{head!r} is not on the {tab} tab: {html[:300]}"
        assert 'class="gs big"' in html, "the cause is not drawn as the large red strip"


def test_a_quiet_session_lights_nothing(tmp_path):
    hidden, html = go(tmp_path, S.routes())
    assert hidden is True and html == "", html


def test_each_of_the_three_causes_shows_its_own_text(tmp_path):
    texts = {}
    for head, build in CAUSES.items():
        _, html = go(tmp_path, build())
        texts[head] = html
    # exactly one of the three heads in each answer
    for head, html in texts.items():
        others = [h for h in CAUSES if h != head]
        assert head in html
        for other in others:
            assert other not in html, f"{other!r} appears under {head!r}"

    by_hand = texts["Paused by you"]
    assert "long_term" in by_hand and SCOPE in by_hand
    assert "No automatic check is involved" in by_hand
    assert "since 11-17 14:12 ET" in by_hand, "when it was first read as paused, in Eastern time"
    assert "carries no time of its own" in by_hand
    assert RESUME in by_hand.replace("&quot;", '"').replace("&#39;", "'")
    assert "failing" not in by_hand.lower() and "failed" not in by_hand.lower(), (
        "a hand pause must not read as a failure")

    auto = texts["Failure check fired"]
    assert "long_term" in auto and SCOPE in auto
    assert "confidence-sequence upper bound under zero" in auto
    assert "sessions 31; upper_bound -4.2" in auto
    assert "11-17 16:25 ET" in auto, "the time it fired, in Eastern time, whatever the viewer's zone"
    assert RESUME in auto.replace("&quot;", '"').replace("&#39;", "'")
    assert "Paused by you" not in auto

    risk = texts["Risk halt — not evidence the strategy failed"]
    assert "LOSING-STREAK HALT" in risk and "any strategy" in risk
    assert "2 losing days in a row against a limit of 2" in risk
    assert "11-17 16:05 ET" in risk, "21:05 UTC is 16:05 Eastern"
    assert "python -m tbot.risk.streak clear" in risk
    assert "not evidence that any strategy failed" in risk
    assert SCOPE not in risk, "the risk halt stops the whole bot; it must not claim long_term only"


def test_a_pause_that_was_not_written_said_no_new_trades(tmp_path):
    """Written false: the check fired and the setting did not change. The banner must say so
    and must never claim trading stopped (R3a-F16)."""
    routes = S.routes(**{"/api/status": status(),
                         "/api/rule_loop": RL.served(RL.report("2026-10-01"),
                                                     pause=RL.pause_record(written=False))})
    hidden, html = go(tmp_path, routes)
    assert hidden is False and "PAUSE NOT APPLIED" in html
    assert "NOT written" in html and "may still open new paper trades" in html
    assert "No new" not in html, "a pause that never happened was described as in force"
    assert "Failure check fired" not in html
    # And the tier is still act, so nothing claims it is paused by hand either.
    assert "Paused by you" not in html


def test_a_failure_check_that_was_written_is_gone_once_trading_resumed(tmp_path):
    """The record stays on disk; the banner goes when the cycle reads act AFTER it fired."""
    resumed = S.routes(**{"/api/status": with_tier("paper", as_of="2026-11-17T22:30:00+00:00",
                                                    age_s=5.0),
                          "/api/rule_loop": RL.served(RL.report("2026-10-01"),
                                                      pause=RL.pause_record())})
    hidden, html = go(tmp_path, resumed)
    assert hidden is True and html == "", html
    # An act reading from BEFORE the check fired says nothing about the resume.
    before = S.routes(**{"/api/status": with_tier("paper", as_of="2026-11-17T20:00:00+00:00",
                                                   age_s=5.0),
                         "/api/rule_loop": RL.served(RL.report("2026-10-01"),
                                                     pause=RL.pause_record())})
    hidden, html = go(tmp_path, before)
    assert hidden is False and "Failure check fired" in html


def test_a_hand_pause_showed_only_after_a_restart(tmp_path):
    """The strip follows the tier the CYCLE re-read: act, then a hand pause, then a resume,
    each on the page's very next refresh, with no restart between them."""
    out = run_page(f"""
      const act={js(S.routes())}; const paused={js(hand_pause())};
      __responses=act; await refresh(); const a=[__els.gstrip.hidden,__els.gstrip.innerHTML];
      __responses=paused; await refresh(); const b=[__els.gstrip.hidden,__els.gstrip.innerHTML];
      __responses=act; await refresh(); const c=[__els.gstrip.hidden,__els.gstrip.innerHTML];
      __out=[a,b,c];""", tmp_path=tmp_path)
    (a_hidden, a_html), (b_hidden, b_html), (c_hidden, c_html) = out
    assert a_hidden is True and a_html == ""
    assert b_hidden is False and "Paused by you" in b_html
    assert c_hidden is True and c_html == "", "the banner did not clear when trading resumed"


def test_an_unknown_tier_is_not_read_as_act_or_as_paused(tmp_path):
    """Before the first cycle publishes, or when the tier is old: an amber 'unknown', never
    'Paused by you' and never silence."""
    no_tier = S.routes(**{"/api/status": {**status(), "strategy_tiers": None}})
    hidden, html = go(tmp_path, no_tier)
    assert hidden is False and "LONG_TERM TIER UNKNOWN" in html and "Paused by you" not in html
    assert 'class="gs warn"' in html and "gs big" not in html
    old = S.routes(**{"/api/status": with_tier("shadow", age_s=3000.0)})
    _, html = go(tmp_path, old)
    assert "LONG_TERM TIER UNKNOWN" in html and "Paused by you" not in html


def test_an_unreadable_pause_record_does_not_blame_the_operator(tmp_path):
    routes = S.routes(**{"/api/status": with_tier("shadow"),
                         "/api/rule_loop": RL.served(RL.report("2026-10-01"),
                                                     pause_state="unreadable",
                                                     pause_note="the automatic-pause state "
                                                                "file is not valid JSON")})
    _, html = go(tmp_path, routes)
    assert "Paused by you" not in html
    assert "Paused — cause not known" in html
    assert "Automatic pause record unreadable" in html


def test_the_most_urgent_cause_is_drawn_first_and_small_ones_last(tmp_path):
    routes = {**streak_halt(), "/api/status": with_tier("shadow"),
              "/api/rule_loop": RL.served(RL.report("2026-10-01"), stale=True)}
    _, html = go(tmp_path, routes)
    heads = [h for h in ("Paused by you", "Risk halt", "Automatic failure check not run since")
             if h in html]
    assert heads == ["Paused by you", "Risk halt", "Automatic failure check not run since"]
    assert html.index("Paused by you") < html.index("Risk halt") < html.index(
        "Automatic failure check not run since")


# --------------------------------------------------- the report is missing or stale (R3b-S3)
def test_a_stale_report_looked_fresh(tmp_path):
    stale = RL.served(RL.report("2026-11-13"), stale=True)
    stale["latest_completed_session"] = "2026-11-16"
    stale["fresh_until"] = "2026-11-17T15:00:00+00:00"
    stale["stale_reason"] = "the report is for the 2026-11-13 session"
    hidden, html = go(tmp_path, S.routes(**{"/api/rule_loop": stale}))
    assert hidden is False
    assert "Automatic failure check not run since 2026-11-13" in html
    assert 'class="gs warn"' in html and "gs big" not in html, (
        "the stale-report item is the SMALLER amber one, not the red strip")
    assert "11-17 10:00 ET" in html and "fails open" in html


@pytest.mark.parametrize("name, rl", [
    ("missing", RL.served(None, available=False, note="no loop report has been written yet")),
    ("not answered", None),
])
def test_a_missing_report_looked_like_a_pass(tmp_path, name, rl):
    routes = S.routes()
    if rl is None:
        del routes["/api/rule_loop"]
    else:
        routes["/api/rule_loop"] = rl
    hidden, html = go(tmp_path, routes)
    assert hidden is False and "Automatic failure check not run" in html, name
    assert 'class="gs warn"' in html and "gs big" not in html
    if rl is not None:
        assert "no loop report has been written yet" in html


def test_a_fresh_report_with_the_check_not_yet_built_is_quiet(tmp_path):
    """Only a missing or stale report lights the amber item; the panel carries the rest."""
    doc = RL.report("2026-10-01", failure_check={"long_term": {"status": "not_run",
                                                              "detail": "T5.6 not built"}})
    hidden, html = go(tmp_path, S.routes(**{"/api/rule_loop": RL.served(doc)}))
    assert hidden is True and html == ""


def test_the_retired_rules_are_listed_beside_a_standing_cause_only(tmp_path):
    doc = RL.report("2026-10-01", retirements=[
        {"rule_id": "tb_fade@v1", "version": 1, "reason": "7 mistakes in 7 sessions"}])
    served = RL.served(doc)
    quiet = go(tmp_path, S.routes(**{"/api/rule_loop": served}))
    assert quiet[0] is True, "a retirement alone is not an alarm"
    lit = go(tmp_path, S.routes(**{"/api/status": with_tier("shadow"), "/api/rule_loop": served}))
    assert "Rules retired in the latest report" in lit[1]
    assert "tb_fade@v1 v1: 7 mistakes in 7 sessions" in lit[1]
    assert 'class="gs quiet"' in lit[1], "the retired list is the smaller, quiet part"


def test_an_automatic_switch_is_a_notice_not_a_pause(tmp_path):
    fired = (dt.datetime.now(dt.UTC) - dt.timedelta(days=1)).isoformat()
    rec = RL.pause_record(action="switch", fired_at=fired, check="rule passed every test")
    _, html = go(tmp_path, S.routes(**{"/api/rule_loop": RL.served(RL.report("2026-10-01"),
                                                                    pause=rec)}))
    assert "Automatic switch made" in html and 'class="gs warn"' in html
    assert "gs big" not in html and "Failure check fired" not in html
    assert "trading is not paused" in html


# -------------------------------------------------------------------- no control (P26)
def test_the_banner_had_a_control(tmp_path):
    """The page-wide lock passes unchanged with the new code in place, and the strip, drawn
    with every cause lit at once, holds no button, form, input, handler or close control."""
    assert violations(PAGE) == []
    routes = {**streak_halt(), "/api/status": with_tier("shadow"),
              "/api/rule_loop": RL.served(
                  RL.report("2026-10-01", retirements=[{"rule_id": "r", "version": 1,
                                                        "reason": "x"}]),
                  pause=RL.pause_record(), stale=True)}
    _, html = go(tmp_path, routes)
    lowered = html.lower()
    for forbidden in ("<button", "<input", "<form", "<select", "<textarea", "onclick", "onsubmit",
                      "contenteditable", "close", "dismiss", "&times;"):
        assert forbidden not in lowered, forbidden
    links = re.findall(r"<a\b[^>]*>", html)
    assert links, "the strip has its data-tab links"
    for link in links:
        tab = re.search(r'data-tab="([^"]+)"', link)
        href = re.search(r'href="#([^"]+)"', link)
        assert tab and href and tab.group(1) == href.group(1) and tab.group(1) in TABS, link


def test_a_server_authored_string_in_the_strip_is_escaped(tmp_path):
    bad = '<img src=x onerror=alert(1)>'
    doc = RL.report("2026-10-01", retirements=[{"rule_id": bad, "version": 1, "reason": bad}])
    rec = RL.pause_record(check=bad, numbers={"k": bad})
    routes = S.routes(**{"/api/status": with_tier("shadow"),
                         "/api/rule_loop": RL.served(doc, pause=rec)})
    _, html = go(tmp_path, routes)
    assert "<img" not in html and "&lt;img" in html


# ------------------------------------------------------------------------- the panel
def panel(tmp_path, rl, *, tab="shadow"):
    routes = S.routes(**{"/api/rule_loop": rl} if rl is not None else {})
    if rl is None:
        del routes["/api/rule_loop"]
    return go(tmp_path, routes, "__out=[__els['rule-loop'].innerHTML, __els['t-rule-loop'].textContent];",
              tab=tab)


def test_the_panel_says_virtual_replay_not_paper_and_shows_every_part(tmp_path):
    doc = RL.report(
        "2026-10-01",
        rules=[RL.rule("long_term@one_a_day", net_today=-12.4, net_total=None, vs_arm_s=1.5,
                       vs_arm_r=None, exposure_sessions=4, judged_sessions=1),
               RL.rule("control@random", kind="control", stage="S2")],
        retirements=[{"rule_id": "old_rule", "version": 2, "reason": "mistake: bad fill"}])
    html, tag = panel(tmp_path, RL.served(doc))
    assert "virtual replay, not paper" in html and tag == "virtual replay, not paper"
    assert "No row here is a trade the bot placed" in html
    assert "registered 12" in html and "candidates 3" in html and "controls 4" in html
    assert "judgements spent 2 of 14" in html
    for stage in ("S0 12", "S1 0", "S4 3", "S7 0"):
        assert stage in html, stage
    for col in ("Exposure sessions", "Session net", "vs arm S", "vs arm R", "Next judgement",
                "Reason for none", "Stage"):
        assert col in html, col
    assert "long_term@one_a_day v1" in html and "-$12.40" in html
    assert "control@random" in html and "control</span>" in html, "a control is labelled"
    assert "old_rule v2: mistake: bad fill" in html
    assert "insufficient: 3 closed lots, floor 30" in html, "the mistake report"
    assert "webull_chain, 312 min, 80% of the session; not judged (coverage 80% under the 90% line)" in html
    assert "$33.00 counted against a guard of $100.00" in html
    assert "long_term: insufficient (9 of 30 sessions)" in html


def test_a_null_net_showed_as_zero(tmp_path):
    """A null net is a dash with its reason beside it; no $0.00 appears for it anywhere."""
    doc = RL.report("2026-10-01", rules=[RL.rule(
        "long_term@one_a_day", net_today=None, net_total=None, vs_arm_s=None, vs_arm_r=None,
        reason_none="coverage 80% under the 90% line, so nothing is judged")])
    html, _ = panel(tmp_path, RL.served(doc))
    row = re.search(r"<tr><td>long_term@one_a_day.*?</tr>", html, re.S).group(0)
    assert "$0" not in row and ">0<" not in row and "0.00" not in row, row
    assert row.count("—") >= 4, "session net, net to date and both arms are dashes"
    assert "coverage 80% under the 90% line, so nothing is judged" in row, (
        "the reason for none is shown beside the dash")


def test_a_real_zero_net_is_still_a_zero(tmp_path):
    """The opposite mistake: treating 0 as missing."""
    doc = RL.report("2026-10-01", rules=[RL.rule(net_today=0.0, net_total=0.0)])
    html, _ = panel(tmp_path, RL.served(doc))
    assert html.count("$0.00") >= 2


def test_a_stale_report_looked_fresh_in_the_panel(tmp_path):
    stale = RL.served(RL.report("2026-11-13"), stale=True)
    stale["stale_reason"] = "the report is for the 2026-11-13 session"
    html, tag = panel(tmp_path, stale)
    assert "STALE" in html and tag == "STALE"
    assert "2026-11-13" in html


def test_a_missing_report_draws_its_note_not_an_empty_table(tmp_path):
    html, tag = panel(tmp_path, RL.served(None, available=False,
                                          note="no loop report has been written yet"))
    assert "no loop report has been written yet" in html and tag == "no report"
    assert "<table" not in html and "$0" not in html
    html, tag = panel(tmp_path, None)
    assert "/api/rule_loop did not answer" in html and tag == "no reading"


def test_a_server_authored_string_in_the_panel_is_escaped(tmp_path):
    bad = '<script>alert(1)</script>'
    doc = RL.report("2026-10-01", rules=[RL.rule(bad, reason_none=bad, next_judgement=bad)],
                    mistakes=[{"rule_id": bad, "text": bad}], notes=[bad])
    html, _ = panel(tmp_path, RL.served(doc))
    assert "<script" not in html and "&lt;script" in html


def test_the_panel_is_drawn_on_the_shadow_tab_and_has_a_browser_check_row(tmp_path):
    drawn, _ = panel(tmp_path, RL.served(RL.report("2026-10-01")), tab="shadow")
    assert "virtual replay, not paper" in drawn
    verify = (Path(__file__).resolve().parents[1] / "scripts" / "verify_ui.py").read_text()
    rows = re.search(r"PANELS\s*=\s*\[(.*?)\n\]", verify, re.S).group(1)
    assert '"Rule loop"' in rows and '"rule-loop"' in rows
    assert 'id="rule-loop"' in PAGE and 'id="rule-loop-sec"' in PAGE
