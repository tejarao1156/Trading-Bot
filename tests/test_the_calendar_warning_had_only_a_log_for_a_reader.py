"""The earnings and deliveries lead-time warning had a log line for a reader (UI-7, CP1-1).

``EarningsCoverage.lead_time_warning`` is built when an unconfirmed event is ten
or fewer trading days away, and its only reader was a log line. Live: "Q3 2026
deliveries", 2026-10-02 09:01 ET, is ``confirmed=False`` and has warned in the
log since 00:00:14 on 28 Sep; "Q3 2026 earnings" (10-21) will start in about a
week. ``/api/news.upcoming`` carried no ``confirmed`` and no ``source``, so the
page could not say a date was only pencilled in.

The severity differs by kind, and the page must say which: if the EARNINGS date
passes unconfirmed the earnings rule (R17) refuses every new position until the
calendar is refreshed; a deliveries or macro lapse refuses nothing.
"""
import dataclasses
import datetime as dt
import logging

from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.data import events as events_module
from tbot.data.events import ScheduledEvent
from tbot.market_calendar import ET
from tbot.risk.rules import r17_no_premium_across_earnings
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import script_code
from tests.test_earnings_calendar import ctx, quote, single_leg
from tests.ui7_support import run, status

PINNED = "2026-09-28 20:00:00"              # 16:00 ET on Monday 28 September


def _client() -> TestClient:
    client = TestClient(create_app(DashboardState(config={"symbol": "TSLA"})))
    client.get("/api/news")                 # warm every lazy import outside the clock
    return client


def _calendar_as_it_stood_on_28_sep(monkeypatch) -> None:
    """The real calendar with Q3 deliveries pencilled in, as it stood on PINNED.

    These tests are about an UNCONFIRMED deliveries date inside the lead-time
    window. On 2 Oct 2026 (CAL-52) that entry was confirmed against Tesla's
    8-K, so the live calendar no longer is one; the tests read the entry as it
    was on the pinned Monday rather than depending on a flag somebody later
    flips.
    """
    monkeypatch.setattr(events_module, "TSLA_SCHEDULE", [
        dataclasses.replace(e, confirmed=False) if e.name == "Q3 2026 deliveries" else e
        for e in events_module.TSLA_SCHEDULE])


def _cal(body: dict, kind: str) -> dict:
    return next(c for c in body["calendar"] if c["kind"] == kind)


def test_the_calendar_lead_time_warning_has_a_reader_on_the_page(monkeypatch, tmp_path):
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the News tab's own
    markup and its `draw("calendar", ...)` wiring (already disconnected from every live
    decision since 2 Nov); `calendarBlock` is left defined, with its own direct unit tests
    elsewhere in this file, and is called directly here too rather than through a `refresh()`
    that no longer draws into `#calendar`. `renderCalChip` (the header's always-visible c-cal
    chip) is untouched by that cut and still runs from `paint()` on every tab."""
    _calendar_as_it_stood_on_28_sep(monkeypatch)
    client = _client()
    with freeze_time(PINNED):
        body = client.get("/api/news").json()
    deliveries = _cal(body, "deliveries")
    assert deliveries["covered"] is True and deliveries["warning"], (
        "the lead-time warning is not served")
    assert deliveries["next"]["name"] == "Q3 2026 deliveries"
    assert deliveries["next"]["confirmed"] is False
    assert deliveries["refuses_new_positions_when_blind"] is False
    assert _cal(body, "earnings")["refuses_new_positions_when_blind"] is True
    # The page draws THAT sentence in the news panel and lights the chip.
    out = run_page(f"calendarBlock({js(body)}); renderCalChip({js(body)});"
                   " __out={block:__els['calendar'].innerHTML, chip:__els['c-cal'].textContent,"
                   " hidden:__els['c-cal'].hidden, cls:__els['c-cal'].className,"
                   " title:__els['c-cal'].title};", tmp_path=tmp_path)
    assert deliveries["warning"].split(".")[0][:60] in out["block"].replace("&#39;", "'")
    assert "If it passes unconfirmed, nothing is refused" in out["block"]
    assert out["hidden"] is False and out["chip"] == "deliveries 2 Oct unconfirmed"
    assert "warn" in out["cls"] and "dead" not in out["cls"]
    assert "pencilled in" in out["title"]


def test_an_unconfirmed_date_was_listed_as_if_it_were_known(monkeypatch, tmp_path):
    """Retired, not deleted blind: this used to prove the "Known ahead" list (`#upcoming`, in
    the News tab's "Breaking news" section) labelled an unconfirmed date as such and left a
    confirmed one alone. UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut
    the News tab's own markup -- `#upcoming`'s rendering was inline code inside the removed
    `want("news")` block, not a separate function the way `calendarBlock` was, so unlike that
    one there is nothing left on the page to call directly. `/api/news.upcoming` is still served
    (proved below) and still carries `confirmed`/`source` for the data this test checked."""
    _calendar_as_it_stood_on_28_sep(monkeypatch)
    client = _client()
    with freeze_time(PINNED):
        body = client.get("/api/news").json()
    by_name = {e["name"]: e for e in body["upcoming"]}
    assert by_name["Q3 2026 deliveries"]["confirmed"] is False
    assert by_name["jobs report Oct"]["confirmed"] is True
    assert by_name["Q3 2026 deliveries"]["source"]
    assert '"upcoming"' not in script_code(), \
        "the Known-ahead list's rendering should be gone with the News tab"


def test_the_confirmed_macro_date_lit_no_warning():
    """'jobs report Oct' on 10-02 is confirmed=True and must not light the chip."""
    client = _client()
    with freeze_time(PINNED):
        body = client.get("/api/news").json()
    macro = _cal(body, "macro")
    assert macro["covered"] is True and macro["warning"] == ""


def _stale(kind: str, when: dt.datetime, *, confirmed=False) -> ScheduledEvent:
    return ScheduledEvent(f"Q9 {kind}", when, kind, source="a guess", confirmed=confirmed)


def test_the_calendar_block_says_which_lapse_stops_new_positions(monkeypatch, tmp_path):
    now = dt.datetime(2026, 10, 22, 11, 0, tzinfo=ET)
    long_past = dt.datetime(2026, 10, 10, 9, 1, tzinfo=ET)     # outside any blackout
    ahead = dt.datetime(2026, 12, 21, 16, 5, tzinfo=ET)
    intent = single_leg(quote=quote(expiry=dt.date(2026, 10, 30)))
    rule_ctx = ctx(now=now, asof=now.date())

    def flags(schedule, macro):
        monkeypatch.setattr(events_module, "TSLA_SCHEDULE", schedule)
        monkeypatch.setattr(events_module, "MACRO_SCHEDULE", macro)
        client = _client()
        with freeze_time(now.astimezone(dt.UTC)):
            body = client.get("/api/news").json()
        return body, r17_no_premium_across_earnings(intent, rule_ctx)

    fine_macro = [_stale("macro", ahead, confirmed=True)]
    # EARNINGS passed unconfirmed: R17 refuses, and the API says it does.
    body, verdict = flags([_stale("earnings", long_past), _stale("deliveries", ahead)],
                          fine_macro)
    assert verdict.passed is False and "calendar" in verdict.detail, verdict.detail
    earnings = _cal(body, "earnings")
    assert earnings["covered"] is False and earnings["refuses_new_positions_when_blind"]
    assert earnings["lapse"]
    out = run_page(f"renderCalChip({js(body)}); calendarBlock({js(body)});"
                   " __out={chip:__els['c-cal'].textContent, cls:__els['c-cal'].className,"
                   " block:__els['calendar'].innerHTML};", tmp_path=tmp_path)
    assert out["chip"] == "earnings date lapsed: no buys" and "dead" in out["cls"]
    assert "New positions are being refused now." in out["block"]
    # DELIVERIES passed unconfirmed: R17 refuses nothing, and the API says so.
    body, verdict = flags([_stale("earnings", ahead, confirmed=True),
                           _stale("deliveries", long_past)], fine_macro)
    assert verdict.passed is True, verdict.detail
    deliveries = _cal(body, "deliveries")
    assert deliveries["covered"] is False
    assert deliveries["refuses_new_positions_when_blind"] is False
    out = run_page(f"renderCalChip({js(body)}); calendarBlock({js(body)});"
                   " __out={chip:__els['c-cal'].textContent, cls:__els['c-cal'].className,"
                   " block:__els['calendar'].innerHTML};", tmp_path=tmp_path)
    assert out["chip"] == "deliveries calendar lapsed"
    assert "warn" in out["cls"] and "dead" not in out["cls"]
    assert "refused now" not in out["block"]
    # MACRO passed: refuses nothing either.
    body, verdict = flags([_stale("earnings", ahead, confirmed=True),
                           _stale("deliveries", ahead, confirmed=True)],
                          [_stale("macro", long_past, confirmed=False)])
    assert verdict.passed is True
    assert _cal(body, "macro")["covered"] is False
    assert _cal(body, "macro")["refuses_new_positions_when_blind"] is False


def test_two_kinds_warning_at_once_say_different_consequences(tmp_path):
    body = {"calendar": [
        {"kind": "earnings", "covered": True, "warning": "earnings calendar: pencilled in",
         "lapse": "", "refuses_new_positions_when_blind": True,
         "next": {"name": "Q3 2026 earnings", "when": "2026-10-21T16:05:00-04:00",
                  "confirmed": False, "source": "s"}},
        {"kind": "deliveries", "covered": True, "warning": "deliveries calendar: pencilled in",
         "lapse": "", "refuses_new_positions_when_blind": False,
         "next": {"name": "Q3 2026 deliveries", "when": "2026-10-02T09:01:00-04:00",
                  "confirmed": False, "source": "s"}},
        {"kind": "macro", "covered": True, "warning": "", "lapse": "",
         "refuses_new_positions_when_blind": False, "next": None}]}
    out = run_page(f"calendarBlock({js(body)}); renderCalChip({js(body)});"
                   " __out={b:__els['calendar'].innerHTML, c:__els['c-cal'].textContent};",
                   tmp_path=tmp_path)
    assert "every new position is refused (the earnings rule)" in out["b"]
    assert "nothing is refused, but that blackout stops working" in out["b"]
    assert out["b"].count("<div") == 2, "a quiet calendar drew a block"
    # The two faces here are of EQUAL severity, so the chip cannot show which
    # is worse: the ordering is proved below with faces that are not equal.
    assert out["c"].startswith("earnings")


def test_the_chip_named_the_milder_lapse_when_a_worse_one_was_present(tmp_path):
    """Unequal severities, the MILD one listed first. A lapsed earnings date
    refuses every new position (dead, "no buys"); a lapsed deliveries calendar
    refuses nothing (warn). The single chip has room for one, and it must be the
    earnings one wherever it sits in the served list."""
    def kind(name, *, covered, blind, warning=""):
        return {"kind": name, "covered": covered, "warning": warning,
                "lapse": "" if covered else f"{name} passed unconfirmed",
                "refuses_new_positions_when_blind": blind,
                "next": ({"name": "n", "when": "2026-10-02T09:01:00-04:00",
                          "confirmed": False, "source": "s"} if warning else None)}

    def chip(*cals):
        return run_page(f"renderCalChip({js({'calendar': list(cals)})}); "
                        "__out={c:__els['c-cal'].textContent, k:__els['c-cal'].className,"
                        " t:__els['c-cal'].title};", tmp_path=tmp_path)

    mild = kind("deliveries", covered=False, blind=False)
    worse = kind("earnings", covered=False, blind=True)
    for order in ((mild, worse), (worse, mild)):
        out = chip(*order)
        assert out["c"] == "earnings date lapsed: no buys", out
        assert "dead" in out["k"].split(), out
        # Both consequences stay reachable in the tooltip, so the milder lapse
        # is shown second, not lost.
        assert "deliveries passed unconfirmed" in out["t"] and "earnings passed" in out["t"]
    # A lapse (sev 1) and a mere unconfirmed date (sev 1) are of one rank; a
    # BLIND lapse outranks a pencilled-in date even when listed last.
    pencilled = kind("deliveries", covered=True, blind=False, warning="pencilled in")
    out = chip(pencilled, worse)
    assert out["c"] == "earnings date lapsed: no buys", out
    out = chip(pencilled, kind("macro", covered=False, blind=False))
    assert out["c"].startswith("deliveries") and "warn" in out["k"], out


def test_a_dashboard_poll_logged_the_calendar_warning(monkeypatch, caplog):
    """A GET must not change state the loop reads. Unflagged, a page poll on the
    web thread logged the day's WARNING and took the loop's once-a-day slot."""
    _calendar_as_it_stood_on_28_sep(monkeypatch)
    client = _client()
    said_before = set(events_module._LEAD_TIME_WARNING_SAID)
    with freeze_time(PINNED), caplog.at_level(logging.WARNING, logger="tbot.data.events"):
        first = client.get("/api/news").json()
        client.get("/api/news")
    assert set(events_module._LEAD_TIME_WARNING_SAID) == said_before
    assert not [r for r in caplog.records if r.name == "tbot.data.events"], (
        "a dashboard poll wrote a WARNING from the events module")
    assert _cal(first, "deliveries")["warning"], "premise: the warning was built"
    # The loop's own callers are unchanged: they still log, once a day.
    now = dt.datetime(2026, 9, 28, 16, 0, tzinfo=ET)
    with caplog.at_level(logging.WARNING, logger="tbot.data.events"):
        events_module.deliveries_coverage(now)
        events_module.deliveries_coverage(now)
    warned = [r for r in caplog.records if r.name == "tbot.data.events"]
    assert len(warned) == 1 and len(events_module._LEAD_TIME_WARNING_SAID) == 1


def test_a_dead_news_read_hid_the_calendar_chip(tmp_path):
    out = run(tmp_path, {"/api/status": status()},
              "{t:__els['c-cal'].textContent, h:__els['c-cal'].hidden,"
              " c:__els['c-cal'].className}")
    assert out["t"] == "calendar: no reading" and out["h"] is False
    assert "warn" in out["c"]
    # A process that does not serve `calendar` says so instead of going quiet.
    news = {"fresh_clusters": 0, "window_hours": 24, "filtered_as_old": 0,
            "social_count": 0, "unscheduled": [], "scheduled": [], "unknown": [],
            "social": [], "upcoming": []}
    out = run(tmp_path, {"/api/status": status(), "/api/news": news},
              "{t:__els['c-cal'].textContent, h:__els['c-cal'].hidden}")
    assert out["t"] == "calendar: not checked by this process" and out["h"] is False
    # Hidden ONLY when every calendar answered as covered with no warning.
    quiet = {**news, "calendar": [
        {"kind": k, "covered": True, "warning": "", "lapse": "",
         "refuses_new_positions_when_blind": k == "earnings", "next": None}
        for k in ("earnings", "deliveries", "macro")]}
    out = run(tmp_path, {"/api/status": status(), "/api/news": quiet},
              "__els['c-cal'].hidden")
    assert out is True


def test_a_server_string_in_the_known_ahead_list_is_escaped():
    """Retired, not deleted blind: same reason as
    test_an_unconfirmed_date_was_listed_as_if_it_were_known above -- the "Known ahead" list's
    rendering was inline code inside the News tab's own removed block, so there is nothing left
    on the page to exercise. The page-wide escaping guard
    (test_no_server_authored_string_reaches_innerhtml_unescaped in test_dashboard_render.py)
    still covers every `${...}` interpolation that remains on the page."""
    assert '"upcoming"' not in script_code(), \
        "the Known-ahead list's rendering should be gone with the News tab"
