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

import ast
import datetime as dt
import re
from pathlib import Path

import pytest

from tests import rule_loop_support as RL
from tests import ui3_support as S
from tests.page_harness import js, run_page
from tests.test_no_control_exists_anywhere_on_the_page import PAGE, violations
from tests.ui7_support import status

TABS = ("paper", "shadow", "data")
OPEN_LINKS = tuple("open=" + sid for sid in ("sec-trades", "sec-strategies", "sec-why", "sec-money", "sec-learning", "sec-health",
                                              "sec-market", "sec-switches", "sec-logs"))
STRIP = "__out=[__els.gstrip.hidden, __els.gstrip.innerHTML];"
TIERS_ACT = {"opening_drive": "paper", "macd_rsi": "paper", "signal_desk": "paper",
             "long_term": "paper"}
SCOPE = ("No new long_term paper trades; shadow and replay tests continue. "
         "Open trades keep their exits.")
RESUME = "python -m tbot.storage.config_sync --set long_term_mode='\"act\"'"
# N6 (20 Nov 2026): what the "Automatic failure check not run" items now say. No automatic pause
# exists (plan task T5.6 is not built), so the old sentence "Nothing pauses long_term
# automatically while there is no loop report" implied that a report would bring one.
NO_PAUSE = "No automatic pause exists yet (plan task T5.6 is not built)"
NO_PAUSE_TAIL_START = NO_PAUSE + ", so a loop report would not add one."
OLD_PAUSE_SENTENCE = "Nothing pauses long_term automatically"
HALTS_OFF = "The paper loss halts are off on paper (your decision of 18 Nov 2026)."
KEEPS = ("Each long_term lot keeps its own stop, its target and its same-day sale "
         "(while long_term_same_day_only is on).")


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


def test_a_hand_pause_after_a_resumed_automatic_pause_read_failure_check_fired(tmp_path):
    """Automatic pause, then the operator resumes, then he pauses by hand: the record on disk is
    still the automatic one. The page must not blame the failure check. A record is in force only
    if the tier has NOT read act since it fired (``last_paper_at``)."""
    rec = RL.pause_record()                       # fired 2026-11-17T16:25-05:00 = 21:25Z
    quiet_rl = RL.served(RL.report("2026-10-01"), pause=rec)

    def routes(last_paper):
        extra = {} if last_paper is None else {"last_paper_at": {"long_term": last_paper}}
        return S.routes(**{"/api/status": with_tier("shadow", **extra), "/api/rule_loop": quiet_rl})

    # act read at 22:30Z, after the 21:25Z firing: resumed, then paused again by hand.
    _, html = go(tmp_path, routes("2026-11-17T22:30:00+00:00"))
    assert "Paused by you" in html, html
    assert "Failure check fired" not in html
    # act last read BEFORE the firing: the automatic pause is what stands.
    _, html = go(tmp_path, routes("2026-11-17T20:00:00+00:00"))
    assert "Failure check fired" in html and "Paused by you" not in html
    # never read as act in this run: the record stands.
    _, html = go(tmp_path, routes(None))
    assert "Failure check fired" in html and "Paused by you" not in html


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
    stale = RL.served(RL.report("2026-11-12"), stale=True)
    stale["latest_completed_session"] = "2026-11-16"
    stale["fresh_until"] = "2026-11-17T15:00:00+00:00"
    stale["due_session"] = "2026-11-13"
    stale["due_by"] = "2026-11-14T15:00:00+00:00"
    stale["stale_reason"] = "the report is for the 2026-11-12 session"
    hidden, html = go(tmp_path, S.routes(**{"/api/rule_loop": stale}))
    assert hidden is False
    assert "Automatic failure check not run since 2026-11-12" in html
    assert 'class="gs warn"' in html and "gs big" not in html, (
        "the stale-report item is the SMALLER amber one, not the red strip")
    assert "the 2026-11-13 session&#39;s report was due by 11-14 10:00 ET" in html, (
        "the item names the DUE session and its deadline, not the latest completed session")
    assert "2026-11-16" not in html
    assert ("so the shadow rule replays on this page are out of date. " + NO_PAUSE_TAIL_START) in html, (
        "N6: the stale item says the replays are old and that no pause exists, not that a pause is waiting")
    assert OLD_PAUSE_SENTENCE not in html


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


G8_NOT_RUN = {"status": "not_run", "detail": "T5.6 not built"}      # G8's exact flat object


@pytest.mark.parametrize("fc, said", [
    (G8_NOT_RUN, "T5.6 not built"),
    ({"long_term": G8_NOT_RUN}, "T5.6 not built"),                    # the withdrawn nested form
    ({"status": "weird", "detail": "a status nobody defined"}, "a status nobody defined"),
    ({"status": "not_run"}, "no failure check was reported"),
    ({}, "no failure check was reported"),
    (None, "no failure check was reported"),
    ("not_run", "no failure check was reported"),                      # any other shape is not run
    (["not_run"], "no failure check was reported"),
])
def test_a_fresh_report_whose_check_never_ran_was_quiet(tmp_path, fc, said):
    """Silence reads as protection that does not exist: the operator chose to act from day one,
    so a fresh report whose long_term check is not_run, unknown or missing lights the amber item."""
    doc = RL.report("2026-10-01", failure_check=fc)
    hidden, html = go(tmp_path, S.routes(**{"/api/rule_loop": RL.served(doc)}))
    assert hidden is False and "Automatic failure check not run" in html, html
    assert 'class="gs warn"' in html and "gs big" not in html
    assert ("the 2026-10-01 loop report says: " + said + ". " + NO_PAUSE_TAIL_START) in html
    assert OLD_PAUSE_SENTENCE not in html
    assert "fails open" not in html


@pytest.mark.parametrize("status", ["ok", "fired", "insufficient"])
def test_a_check_that_ran_keeps_the_strip_quiet(tmp_path, status):
    for fc in ({"status": status, "detail": "x", "sessions": 9, "floor": 30},
               {"long_term": {"status": status, "detail": "x"}}):
        doc = RL.report("2026-10-01", failure_check=fc)
        hidden, html = go(tmp_path, S.routes(**{"/api/rule_loop": RL.served(doc)}))
        assert hidden is True and html == "", (status, html)


def test_the_flat_failure_check_reaches_the_panel_in_either_shape(tmp_path):
    for fc in (G8_NOT_RUN, {"long_term": G8_NOT_RUN}):
        html, _ = panel(tmp_path, RL.served(RL.report("2026-10-01", failure_check=fc)))
        assert "long_term: not_run" in html and "T5.6 not built" in html, fc
    html, _ = panel(tmp_path, RL.served(RL.report("2026-10-01", failure_check=None)))
    assert "Automatic failure check" in html and "not reported" in html


def test_the_unavailable_report_items_say_nothing_pauses_not_fails_open(tmp_path):
    missing = RL.served(None, available=False, note="no loop report has been written yet")
    _, html = go(tmp_path, S.routes(**{"/api/rule_loop": missing}))
    assert NO_PAUSE in html and OLD_PAUSE_SENTENCE not in html
    assert "fails open" not in html


def _unlit_cases():
    """The four 'Automatic failure check not run' items: not answered, missing, stale, and a
    fresh report whose check never ran."""
    missing = RL.served(None, available=False, note="no loop report has been written yet")
    stale = RL.served(RL.report("2026-11-12"), stale=True)
    stale["due_session"] = "2026-11-13"
    stale["due_by"] = "2026-11-14T15:00:00+00:00"
    fresh = RL.served(RL.report("2026-10-01", failure_check=G8_NOT_RUN))
    return {"not answered": None, "missing": missing, "stale": stale, "fresh, check not run": fresh}


@pytest.mark.parametrize("name", ["not answered", "missing", "stale", "fresh, check not run"])
def test_the_alert_implied_a_pause_that_does_not_exist(tmp_path, name):
    """N6: no automatic pause is built (plan task T5.6), so a loop report would not add one.
    Each item says that, says what still protects a long_term lot, and says the paper loss
    halts are off only while the page has read ``paper_halts_off`` true."""
    rl = _unlit_cases()[name]
    for halts_off in (True, False):
        routes = S.routes(**{"/api/drawdown": S.drawdown(paper_halts_off=halts_off)})
        if rl is None:
            del routes["/api/rule_loop"]
        else:
            routes["/api/rule_loop"] = rl
        hidden, html = go(tmp_path, routes)
        assert hidden is False and "Automatic failure check not run" in html, (name, html)
        assert NO_PAUSE in html, (name, html)
        assert OLD_PAUSE_SENTENCE not in html, "the old sentence implied a report would pause long_term"
        assert KEEPS in html and "stop" in html and "target" in html and "same-day sale" in html
        assert ("paper loss halts are off on paper" in html) is halts_off, (name, halts_off)
        assert 'class="gs warn"' in html and "gs big" not in html
    no_drawdown = S.routes()
    del no_drawdown["/api/drawdown"]
    if rl is None:
        del no_drawdown["/api/rule_loop"]
    else:
        no_drawdown["/api/rule_loop"] = rl
    _, html = go(tmp_path, no_drawdown)
    assert "paper loss halts are off" not in html, (
        "unknown is not true: with no drawdown read the page must not say the halts are off")
    assert NO_PAUSE in html


@pytest.mark.parametrize("name, drawdown", [
    ("no paper_halts_off key", S.drawdown()),
    ("paper_halts_off null", S.drawdown(paper_halts_off=None)),
    ("an unavailable read that still carries true", {**S.drawdown(paper_halts_off=True), "available": False}),
    ("a truthy string", S.drawdown(paper_halts_off="true")),
])
def test_the_alert_said_the_halts_were_off_without_reading_that_they_were(tmp_path, name, drawdown):
    """Unknown is not true: the halts sentence needs an AVAILABLE drawdown read whose
    ``paper_halts_off`` is exactly true. Survivors N6-e (``!==false``) and N6-f (no ``available``
    check) of the verifier's mutation run."""
    routes = S.routes(**{"/api/drawdown": drawdown})
    del routes["/api/rule_loop"]
    _, html = go(tmp_path, routes)
    assert NO_PAUSE in html, name
    assert "paper loss halts are off" not in html, name


def test_the_unconfirmed_report_item_is_unchanged(tmp_path):
    """The one item that never said a pause was waiting keeps its words."""
    unconfirmed = RL.served(RL.report("2026-10-01"), stale=None)
    unconfirmed["stale_reason"] = "the clock is odd"
    hidden, html = go(tmp_path, S.routes(**{"/api/rule_loop": unconfirmed}))
    assert hidden is False and "Automatic failure check not confirmed" in html
    assert "this page cannot tell whether the loop report is current (the clock is odd)." in html
    assert "No automatic pause exists yet" not in html


VIEW = "web/rule_loop_view.py"
_WRITE_ATTRS = {"write_text", "write_bytes", "write", "writelines", "dump", "touch", "unlink",
                "rename", "mkdir", "rmdir", "symlink_to", "chmod"}
_WRITE_IMPORTS = {"tempfile", "shutil"}


def _write_mode(call):
    """True when an ``open(...)``/``.open(...)`` call names a mode that can write."""
    mode = None
    if len(call.args) >= (2 if isinstance(call.func, ast.Name) else 1):
        arg = call.args[1 if isinstance(call.func, ast.Name) else 0]
        mode = arg.value if isinstance(arg, ast.Constant) else "?"
    for kw in call.keywords:
        if kw.arg == "mode":
            mode = kw.value.value if isinstance(kw.value, ast.Constant) else "?"
    return isinstance(mode, str) and (mode == "?" or any(c in mode for c in "wax+"))


def t56_offenders(files):
    """Why the page's 'No automatic pause exists yet' is no longer true, from ``{relative path:
    source}`` of ``src/tbot``. T5.6 would (a) add the ``paper_auto_switch_enabled`` setting, (b) write
    ``paper_auto_switch_state.json``: by its name, by the existing ``PAUSE_STATE_FILE`` /
    ``PAUSE_SCHEMA`` constants (the natural way), or (c) write from inside ``web/rule_loop_view.py``
    itself (today a pure reader: no write call, no ``open`` for writing)."""
    out = []
    for rel, text in sorted(files.items()):
        if "paper_auto_switch_enabled" in text:
            out.append((rel, "defines or reads the paper_auto_switch_enabled setting"))
        if rel != VIEW:
            if "paper_auto_switch_state.json" in text or "paper_auto_switch/1" in text:
                out.append((rel, "names the automatic-pause state file or its schema (a writer?)"))
            if re.search(r"\b(PAUSE_STATE_FILE|PAUSE_SCHEMA)\b", text):
                out.append((rel, "uses the rule_loop_view PAUSE_STATE_FILE / PAUSE_SCHEMA constant"))
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                if (isinstance(fn, ast.Attribute) and fn.attr in _WRITE_ATTRS) or (
                        name == "open" and _write_mode(node)) or (
                        isinstance(fn, ast.Attribute) and fn.attr in ("replace", "rename")
                        and isinstance(fn.value, ast.Name) and fn.value.id == "os"):
                    out.append((rel, f"a write call ({name}) in the view that only reads"))
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                        else [node.module or ""])
                if _WRITE_IMPORTS & {m.split(".")[0] for m in mods}:
                    out.append((rel, "imports a module that writes files"))
    return out


def _tree():
    from tests.test_dashboard_render import INDEX

    src = INDEX.parents[2]                                  # .../src/tbot
    return {p.relative_to(src).as_posix(): p.read_text(encoding="utf-8")
            for p in sorted(src.rglob("*.py"))}


def test_the_page_said_no_pause_exists_after_one_was_built():
    """The sentence 'No automatic pause exists yet' is a claim about the code. When plan task
    T5.6 lands (a writer of the pause state file, or the switch setting) the page must be
    rewritten, so this fails the build the day it does (the pattern of the Apply-gate guard)."""
    assert "No automatic pause exists yet" in PAGE
    offenders = t56_offenders(_tree())
    assert not offenders, (
        "T5.6 exists: rewrite noPauseTail in the page (and the N6 wording) - " + repr(offenders))


_NEW_MODULE = "learning/auto_switch.py"


@pytest.mark.parametrize("source, why", [
    ("from tbot.web.rule_loop_view import PAUSE_STATE_FILE\n"
     "def go(d):\n    (d / PAUSE_STATE_FILE).write_text('{}')\n", "constant"),
    ("import tbot.web.rule_loop_view as v\nNAME = v.PAUSE_SCHEMA\n", "schema constant"),
    ("def go(d):\n    (d / 'paper_auto_switch_state.json').write_text('{}')\n", "literal file name"),
    ("DEFAULTS = {'paper_auto_switch_enabled': False}\n", "setting"),
])
def test_a_pause_writer_slipped_past_the_t56_guard(source, why):
    """P6: the guard saw the literal setting and the literal file name only. A writer that reuses
    the EXISTING constants (the natural way) passed, and the page kept saying no pause exists."""
    assert t56_offenders({_NEW_MODULE: source}), why


def test_a_pause_writer_inside_the_rule_loop_view_slipped_past_the_t56_guard():
    base = _tree()[VIEW]
    assert t56_offenders({VIEW: base}) == [], "the view is a pure reader today"
    for added in ("\ndef _w(p):\n    p.write_text('{}')\n",
                  "\ndef _w(p):\n    with open(p, 'w') as f:\n        f.write('{}')\n",
                  "\ndef _w(p):\n    open(p, mode='a').close()\n",
                  "\nimport os\n\ndef _w(a, b):\n    os.replace(a, b)\n",
                  "\nimport tempfile\n"):
        assert t56_offenders({VIEW: base + added}), added


def test_a_reader_was_called_a_pause_writer():
    """The other side: reads (and ``str.replace``) in the view are not writes."""
    base = _tree()[VIEW]
    for added in ("\ndef _r(p):\n    return open(p).read()\n",
                  "\ndef _r(p):\n    return open(p, 'r').read().replace('a', 'b')\n",
                  "\ndef _r(p):\n    return p.read_text()\n"):
        assert t56_offenders({VIEW: base + added}) == [], added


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
        # Layout C (26 Nov 2026): a strip link opens a SECTION (`open=sec-...`; it named a tab before), and the target is still the name.
        assert tab and href and tab.group(1) == href.group(1) and tab.group(1) in OPEN_LINKS, link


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


def test_the_watched_record_is_shown_beside_the_rule_and_labelled_not_judged(tmp_path):
    """R3c-B1: a rule's watched record is shown. Null is a dash, a real figure is a figure."""
    doc = RL.report("2026-10-01", rules=[
        RL.rule("long_term@one_a_day", watched_exposure_sessions=3, watched_net=-4.0),
        RL.rule("quiet@rule", watched_exposure_sessions=None, watched_net=None)])
    html, _ = panel(tmp_path, RL.served(doc))
    assert "watched (not judged)" in html
    one = re.search(r"<tr><td>long_term@one_a_day.*?</tr>", html, re.S).group(0)
    assert "3 sessions" in one and "-$4.00" in one
    two = re.search(r"<tr><td>quiet@rule.*?</tr>", html, re.S).group(0)
    assert "$0" not in two and "0 sessions" not in two, two
    assert "watched (not judged)</th>" in html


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


def test_the_failure_check_block_hid_the_alert_function_s_own_status_variable():
    """G9's re-verification (NN5): inside ``ruleLoopAlerts`` the failure-check block declared its
    own ``const st`` (the check's status text) in a scope that already holds ``st``, the
    ``/api/status`` answer. The inner one shadowed the outer for the rest of that block: a later
    edit that read ``st.strategy_tiers`` there would have read a string. One name, one meaning."""
    fn = re.search(r"function ruleLoopAlerts\(D,otherCause\)\{.*?\n\}\nfunction globalAlerts",
                   PAGE, re.S)
    assert fn, "ruleLoopAlerts is no longer where this test looks for it"
    declared = re.findall(r"\b(?:const|let|var)\s+st\b", fn.group(0))
    assert len(declared) == 1, f"{len(declared)} declarations of `st` inside ruleLoopAlerts"
