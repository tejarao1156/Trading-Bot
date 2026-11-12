"""The Strategies tab and ``GET /api/strategies``: each test is named after the mistake it catches.

STRATEGY-SPACE (3 Nov 2026, paper only). The strategy space writes one file, ``view.json``
(docs/strategy-space.md section 14.1), every in-session cycle. ``tbot.web.strategy_space_view``
reads it for the route; the tab in ``index.html`` draws it. Neither can act on the bot. The writer
is built in parallel (group G3B), so everything here runs on a SYNTHETIC view
(``tests/ui7_routes.strategies_view``) whose ids and grouping are the design's and whose every
number is made up.

The first half is the reader and the route (Python). The second half runs the SERVED page script in
node against the fake DOM (``tests/page_harness.py``) and reads back what it drew; the real-browser
checks for the same tab are in ``tests/test_the_tabbed_page_in_a_real_browser.py``.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tbot.market_calendar import ET
from tbot.web import strategy_space_view as ssv
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, script_code
from tests.ui7_routes import (
    SS_BOTS,
    SS_GALLERY_IDS,
    in_session_routes,
    strategies_payload,
    strategies_view,
)

# A Tuesday inside a regular session (the calendar says 09:30 to 16:00), and the stamps around it.
IN_SESSION = dt.datetime(2026, 11, 3, 11, 0, 0, tzinfo=ET)
AFTER_CLOSE = dt.datetime(2026, 11, 3, 17, 0, 0, tzinfo=ET)
NEXT_OPEN_PLUS = dt.datetime(2026, 11, 4, 9, 31, 0, tzinfo=ET)
SATURDAY = dt.datetime(2026, 11, 7, 11, 0, 0, tzinfo=ET)


@pytest.fixture(autouse=True)
def _fresh_cache():
    """The reader keeps a cache keyed by file identity; each test starts with none."""
    ssv._cache.clear()
    yield
    ssv._cache.clear()


def _ago(now: dt.datetime, seconds: float) -> str:
    return (now - dt.timedelta(seconds=seconds)).isoformat()


def write_view(data_dir: Path, view: dict | None = None, *, raw: str | bytes | None = None) -> Path:
    folder = data_dir / "strategy_space"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "view.json"
    if raw is None:
        path.write_text(json.dumps(view), encoding="utf-8")
    elif isinstance(raw, bytes):
        path.write_bytes(raw)
    else:
        path.write_text(raw, encoding="utf-8")
    return path


def served(data_dir: Path, now: dt.datetime = IN_SESSION, cycle: int = 60) -> dict:
    return ssv.payload(data_dir, now=now, cycle_seconds=cycle)


def client_for(data_dir: Path | None, **config) -> TestClient:
    cfg = {"symbol": "TSLA", "capital": 1000.0, **config}
    if data_dir is not None:
        cfg["data_dir"] = str(data_dir)
    return TestClient(create_app(DashboardState(config=cfg)), raise_server_exceptions=False)


# ======================================================================= the route and NaN
def test_the_route_served_nan_and_the_page_broke(tmp_path):
    """Starlette encodes with ``allow_nan=False``. ONE NaN in the view can turn the whole endpoint
    into a 500 and the tab into "did not answer". Python's ``json.loads`` ACCEPTS the bare tokens
    ``NaN`` and ``Infinity`` (and ``1e999``), so a writer slip reaches the encoder unless the
    reader scrubs it: a non-finite number is unknown, so it is served as ``null``, never zero."""
    view = json.dumps(strategies_view(as_of=_ago(dt.datetime.now(ET), 5)))
    poisoned = view.replace('"hurdle_bp": 11.5', '"hurdle_bp": NaN') \
                   .replace('"z": 2.77', '"z": Infinity') \
                   .replace('"close": 345.1', '"close": 1e999', 1) \
                   .replace('"score": 0.31', '"score": -Infinity', 1)
    assert "NaN" in poisoned and "Infinity" in poisoned and "1e999" in poisoned, "premise"
    write_view(tmp_path, raw=poisoned)
    response = client_for(tmp_path).get("/api/strategies")
    assert response.status_code == 200, response.text[:200]
    body = response.json()
    assert body["available"] is True
    assert body["evidence"]["hurdle_bp"] is None and body["evidence"]["z"] is None
    rank = body["ranking"][0]
    assert rank["score"] is None, "-Infinity was served as a number"
    adapt = next(b for b in body["boxes"] if b["id"] == "O01")
    assert adapt["sides"]["call"]["reading"]["values"]["close"] is None
    assert "NaN" not in response.text and "Infinity" not in response.text
    # What saved the response above is pydantic, which writes NaN as null for a route annotated
    # ``-> dict`` (a property of this FastAPI version and of that annotation, not of this reader:
    # the same dict returned from an unannotated route is a 500). The reader's OWN output must be
    # strict JSON, so that Starlette's encoder (``allow_nan=False``) accepts it from any route.
    from starlette.responses import JSONResponse

    strict = served(tmp_path)
    assert JSONResponse(strict).body, "the reader's output is not strict JSON"
    json.dumps(strict, allow_nan=False)


def test_a_missing_view_json_made_the_route_raise(tmp_path):
    """Before the bot has written a view (the first minutes of a session, a fresh checkout, the
    strategy space switched off) there is no file. That is ``available: false`` with the reason in
    words, not an exception and not an empty table."""
    body = client_for(tmp_path).get("/api/strategies").json()
    assert body["available"] is False
    assert "has not written a view yet" in body["note"]
    nowhere = client_for(tmp_path / "no" / "such" / "dir").get("/api/strategies")
    assert nowhere.status_code == 200 and nowhere.json()["available"] is False
    assert "has not written a view yet" in nowhere.json()["note"]
    # the reader itself, called directly, fails soft too (the route's own guard is tested below)
    assert served(tmp_path)["available"] is False


def test_the_route_raised_when_the_view_reader_failed(tmp_path, monkeypatch):
    """A panel never raises into the page: whatever the reader throws, the route answers 200 with
    ``available: false`` and the exception's NAME (not its message, which can carry a path)."""
    def boom(*_a, **_k):
        raise RuntimeError("/secret/path/view.json exploded")

    monkeypatch.setattr(ssv, "payload", boom)
    response = client_for(tmp_path).get("/api/strategies")
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is False and "RuntimeError" in body["note"]
    assert "/secret/path" not in response.text


def test_the_strategies_route_never_serves_an_absolute_filesystem_path(tmp_path):
    """The page is reachable through a public tunnel, and ``/api/strategies`` serves the writer's
    free text as the writer wrote it. The live writer interpolates exception messages into that text
    (``f"{type(exc).__name__}: {exc}"``), and an ``OSError``'s message carries the path of the file:
    ``/Users/<account name>/.trading-bot/...``. ``/api/drawdown`` had the same hole
    (test_the_drawdown_panel_never_serves_an_absolute_filesystem_path) and every sibling reader
    serves ``path.name``. Each place the writer puts such text is poisoned here; the file's name is
    kept, where it lives is not."""
    view = strategies_view(as_of=_ago(dt.datetime.now(ET), 5))
    view["note"] = ("FileNotFoundError: [Errno 2] No such file or directory: "
                    "'/Users/someone/.trading-bot/bars/webull-2026-11-03.jsonl'")
    view["settings_notes"] = ["strategy_space_bound_z 9 is above its ceiling "
                              "(see /home/someone/tbot/settings.json); using 4.0"]
    view["inputs"]["minutes"]["history_error"] = (
        'PermissionError: [Errno 13] Permission denied: '
        '"/private/var/folders/zz/T/pytest-of-someone/history.jsonl".')
    view["inputs"]["daily"]["reason"] = r"C:\Users\someone\AppData\tbot\daily.parquet could not be read"
    view["selector"]["last_no_pick"] = "the log /var/log/tbot/cycle.log was not writable."
    view["possible_buys"]["put"]["none"] = "no quote: OSError(/opt/tbot/chain.json)"
    view["evidence"]["note"] = f"read from {tmp_path}/strategy_space/evidence/backtest.json"
    side = next(b for b in view["boxes"] if b["id"] == "O15")["sides"]["call"]
    side["reading"]["refused"] = "error: OSError: /srv/data/someone/bars.bin: device busy"
    side["reading"]["values"]["file"] = "/Users/someone/x.csv"
    side["shadow"]["note"] = ("the shadow book at /Users/someone/.trading-bot/strategy_space/ "
                              "could not be saved")
    plain_text = "and/or the 5-min/15-min bars, rank 1/2, 2026/11/03, bid/ask, +1.2%/day (see /api/macd_rsi)"
    next(b for b in view["boxes"] if b["id"] == "O01")["reason"] = plain_text
    write_view(tmp_path, view)
    response = client_for(tmp_path).get("/api/strategies")
    assert response.status_code == 200
    body, text = response.json(), response.text
    for leak in ("/Users/", "/home/", "/private/", "/var/", "/opt/", "/srv/", "Users", "someone",
                 str(tmp_path)):
        assert leak not in text, f"{leak!r} reached the page"
    assert body["note"] == ("FileNotFoundError: [Errno 2] No such file or directory: "
                            "'webull-2026-11-03.jsonl'")
    assert body["settings_notes"][0].endswith("(see settings.json); using 4.0")
    assert body["inputs"]["minutes"]["history_error"].endswith(
        'Permission denied: "history.jsonl".')
    assert body["inputs"]["daily"]["reason"] == "daily.parquet could not be read"
    assert body["selector"]["last_no_pick"] == "the log cycle.log was not writable."
    assert body["possible_buys"]["put"]["none"] == "no quote: OSError(chain.json)"
    assert body["evidence"]["note"] == "read from backtest.json"
    served_side = next(b for b in body["boxes"] if b["id"] == "O15")["sides"]["call"]
    assert served_side["reading"]["refused"] == "error: OSError: bars.bin: device busy"
    assert served_side["reading"]["values"]["file"] == "x.csv"
    assert served_side["shadow"]["note"] == "the shadow book at strategy_space could not be saved"
    # what is not a path is left alone
    assert next(b for b in body["boxes"] if b["id"] == "O01")["reason"] == plain_text
    assert next(b for b in body["boxes"] if b["id"] == "O01")["source_url"] == \
        "https://example.test/quantjourney-bt/strategies/o01.py"
    assert next(b for b in body["boxes"] if b["id"] == "BOT-DRIVE")["endpoint"] == "/api/opening_drive"


@pytest.mark.parametrize("text,expected", [
    ("", ""),
    ("no slash at all", "no slash at all"),
    ("https://example.test/a/b/c.py", "https://example.test/a/b/c.py"),
    ("and/or 5-min/15-min rank 1/2 2026/11/03 bid/ask +1.2%/day", None),
    ("see /api/macd_rsi and /api/strategies", None),
    ("~/.trading-bot/bars/x.jsonl", None),
    ("/Users/someone/x.json", "x.json"),
    ("/Users/someone", "<path>"),                  # a home directory's name is the account's name
    ("C:\\Users\\someone", "<path>"),
    ("C:/Users/someone/x.json", "x.json"),
    ("at /Users/someone/.trading-bot/", "at .trading-bot"),
    ("saved to /Users/a/b/c.json.", "saved to c.json."),   # a full stop ends the sentence, not the path
    ("the home is /Users/someone.", "the home is <path>."),
    ("(/home/a/b.txt)", "(b.txt)"),
    ("'/var/log/x.log' and \"/opt/y/z.cfg\"", "'x.log' and \"z.cfg\""),
    ("/a/b/c /d/e/f", "c f"),
    ("TBOT_DATA_DIR=/data/tbot/run", "TBOT_DATA_DIR=run"),
])
def test_a_path_in_the_writers_text_was_served_whole(text, expected):
    """The scrub keeps the file's name and drops where it lives, and leaves alone every slash that
    is not the start of a path: a URL, ``and/or``, a ratio, a date, a route on this dashboard."""
    assert ssv._scrub_paths(text) == (text if expected is None else expected)


def test_the_route_fell_back_to_the_home_directory(tmp_path, monkeypatch):
    """Other file readers on this dashboard fall back to ``~/.trading-bot`` when the config names
    no data directory. This one must not: a test or a stub app with no ``data_dir`` would read the
    operator's real bot folder. No data directory means no view."""
    home = tmp_path / "home"
    write_view(home / ".trading-bot", strategies_view(as_of=_ago(dt.datetime.now(ET), 5)))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("TBOT_DATA_DIR", str(home / ".trading-bot"))
    body = client_for(None).get("/api/strategies").json()
    assert body["available"] is False and "no data directory" in body["note"]
    assert ssv.payload("", now=IN_SESSION, cycle_seconds=60)["available"] is False
    assert ssv.payload(None, now=IN_SESSION, cycle_seconds=60)["available"] is False


def test_the_route_ignored_the_configured_cycle_length(tmp_path, monkeypatch):
    """Staleness is counted in cycles, and the cycle length is configurable (``cycle_seconds``).
    At 600 s a view 5 minutes old is on schedule; judged against a typed 60 it is stale all day."""
    seen: list[tuple] = []

    def spy(data_dir, *, now, cycle_seconds):
        seen.append((data_dir, now.tzinfo is not None, cycle_seconds))
        return {"available": False, "note": "spy"}

    monkeypatch.setattr(ssv, "payload", spy)
    client_for(tmp_path, cycle_seconds=600).get("/api/strategies")
    client_for(tmp_path).get("/api/strategies")
    assert seen == [(str(tmp_path), True, 600), (str(tmp_path), True, 60)]


def test_the_strategies_route_accepted_a_write_verb(tmp_path):
    """CLAUDE.md section 7: the dashboard is read-only. This path answers GET and nothing else."""
    client = client_for(tmp_path)
    app = client.app
    matched = [r for r in app.routes if getattr(r, "path", None) == "/api/strategies"]
    assert matched and all(getattr(r, "methods", set()) == {"GET"} for r in matched)
    for verb in ("post", "put", "patch", "delete"):
        assert getattr(client, verb)("/api/strategies").status_code == 405, verb


# ======================================================================= schema and shape
@pytest.mark.parametrize("schema", [2, 0, "1", 1.5, True, None])
def test_a_view_of_another_schema_was_shown_as_current(tmp_path, schema):
    """A newer writer, an older file or a hand-edited one: any schema but exactly the integer 1 is
    not this page's, and is never drawn as a current view. (``True == 1`` in Python, so a boolean
    would have passed a bare equality check.)"""
    view = strategies_view(as_of=_ago(IN_SESSION, 5))
    view["schema"] = schema
    write_view(tmp_path, view)
    body = served(tmp_path)
    assert body["available"] is False
    assert "schema" in body["note"] and "not shown as current" in body["note"]
    assert "boxes" not in body, "the foreign view's contents were still served"


def test_a_view_with_no_schema_at_all_was_shown_as_current(tmp_path):
    view = strategies_view(as_of=_ago(IN_SESSION, 5))
    del view["schema"]
    write_view(tmp_path, view)
    assert served(tmp_path)["available"] is False


@pytest.mark.parametrize("raw", [
    "", "not json at all", '{"schema": 1, "as_of": ', "[1, 2, 3]", "null", '"a string"',
    b"\xff\xfe\x00binary", "{" * 5000,
])
def test_an_unreadable_view_was_drawn_or_raised(tmp_path, raw):
    """Truncated, empty, binary, not an object, or nested far beyond any view: unavailable, with
    the reason, and never an exception into the loop or the page."""
    write_view(tmp_path, raw=raw)
    body = served(tmp_path)
    assert body["available"] is False and body["note"]
    assert client_for(tmp_path).get("/api/strategies").status_code == 200


def test_a_view_json_that_was_a_directory_raised(tmp_path):
    """Whatever sits at the path (a directory, a file the process may not read) is an answer in
    words, never an exception: this runs in a request thread beside the trading loop."""
    (tmp_path / "strategy_space" / "view.json").mkdir(parents=True)
    body = served(tmp_path)
    assert body["available"] is False and "IsADirectoryError" in body["note"]
    assert client_for(tmp_path).get("/api/strategies").status_code == 200
    if os.geteuid() == 0:                      # root reads through a mode of 0
        return
    unreadable = tmp_path / "locked"
    write_view(unreadable, strategies_view(as_of=_ago(IN_SESSION, 5)))
    (unreadable / "strategy_space" / "view.json").chmod(0)
    try:
        locked = served(unreadable)
    finally:
        (unreadable / "strategy_space" / "view.json").chmod(0o600)
    assert locked["available"] is False and "PermissionError" in locked["note"]


def test_a_view_nested_beyond_any_the_writer_makes_was_followed(tmp_path):
    deep: object = 1
    for _ in range(40):
        deep = [deep]
    view = strategies_view(as_of=_ago(IN_SESSION, 5))
    view["selector"]["last_pick"] = deep
    write_view(tmp_path, view)
    body = served(tmp_path)
    assert body["available"] is False and "nests deeper than any view" in body["note"]


def test_a_view_over_the_size_ceiling_was_read_into_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(ssv, "_MAX_VIEW_BYTES", 200)
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 5)))
    body = served(tmp_path)
    assert body["available"] is False and "larger than any view" in body["note"]


def test_a_view_without_a_timezone_was_given_one(tmp_path):
    """CLAUDE.md section 1: a naive timestamp is an error, not a default-to-UTC. A view whose
    ``as_of`` carries no offset has an age nobody can state, so it is not shown as current."""
    for bad in ("2026-11-03T10:59:30", "", None, 12345, "yesterday", "2026-11-03"):
        view = strategies_view(as_of=_ago(IN_SESSION, 30))
        view["as_of"] = bad
        write_view(tmp_path, view)
        body = served(tmp_path)
        assert body["available"] is False and "as_of" in body["note"], bad
        ssv._cache.clear()


def test_a_naive_clock_was_guessed_as_utc(tmp_path):
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 5)))
    with pytest.raises(ValueError, match="timezone-aware"):
        ssv.payload(tmp_path, now=dt.datetime(2026, 11, 3, 11, 0, 0), cycle_seconds=60)


def test_a_view_with_no_list_of_boxes_was_drawn(tmp_path):
    for boxes in (None, {}, "54 boxes", 54):
        view = strategies_view(as_of=_ago(IN_SESSION, 5))
        view["boxes"] = boxes
        write_view(tmp_path, view)
        body = served(tmp_path)
        assert body["available"] is False and "boxes" in body["note"], boxes
        ssv._cache.clear()


# ======================================================================= freshness
def test_a_stale_view_looked_fresh(tmp_path):
    """Inside the session a view older than three cycles is stale, and the payload says so with
    the reason. Decided in SESSION time, like the opening drive's chip: the boundary is exactly
    three cycles (180 s at 60), judged on a strict "older than"."""
    for age, stale in ((30, False), (179, False), (180, False), (181, True), (900, True)):
        write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, age)))
        body = served(tmp_path)
        assert body["available"] is True
        assert body["stale"] is stale, (age, body["stale_why"])
        assert body["age_s"] == pytest.approx(age, abs=0.1)
        assert body["market_closed"] is False
        assert bool(body["stale_why"]) is stale
        ssv._cache.clear()
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 900)))
    why = served(tmp_path)["stale_why"]
    assert why.startswith("The view is 900 s old") and "3 cycles of 60 s" in why


def test_a_view_claimed_its_own_freshness(tmp_path):
    """The file may carry keys of the same names as the served ones (``stale``, ``age_s``,
    ``available``). The reader's own arithmetic wins, always."""
    view = strategies_view(as_of=_ago(IN_SESSION, 900))
    view.update(stale=False, age_s=0.0, stale_why="", available=False, market_closed=True,
                cycle_seconds=999999, box_counts={"complete": True})
    write_view(tmp_path, view)
    body = served(tmp_path)
    assert body["available"] is True and body["stale"] is True and body["age_s"] == 900.0
    assert body["market_closed"] is False and body["cycle_seconds"] == 60.0
    assert body["box_counts"]["received"]["total"] == 54


def test_the_cycle_length_was_not_what_the_config_said(tmp_path):
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 300)))
    assert served(tmp_path, cycle=60)["stale"] is True
    assert served(tmp_path, cycle=600)["stale"] is False, "5 minutes is on schedule at 600 s"
    for junk in (0, -5, float("nan"), None, "soon"):
        assert served(tmp_path, cycle=junk)["cycle_seconds"] == 60.0, junk


def test_the_page_alarmed_all_night_about_a_view_the_market_had_closed_on(tmp_path):
    """With the market closed the last view of the session is the right thing to show. It is not
    stale; the payload says why, and still serves the age so the page can print it."""
    write_view(tmp_path, strategies_view(as_of=_ago(AFTER_CLOSE, 3600)))
    body = served(tmp_path, AFTER_CLOSE)
    assert body["stale"] is False and body["stale_why"] == "market closed"
    assert body["market_closed"] is True and body["age_s"] == 3600.0
    # the weekend: Friday's last view is the last view of the session that closed last, on Saturday
    # and on Monday before the open (a Tuesday view read on Saturday is not: Wednesday to Friday
    # closed since, see test_the_last_view_of_the_session_was_a_view_from_before_the_last_session)
    friday = dt.datetime(2026, 11, 6, 15, 59, 0, tzinfo=ET)
    write_view(tmp_path, strategies_view(as_of=friday.isoformat()))
    ssv._cache.clear()
    weekend = served(tmp_path, SATURDAY)
    assert weekend["stale"] is False and weekend["market_closed"] is True
    monday_early = served(tmp_path, dt.datetime(2026, 11, 9, 7, 0, 0, tzinfo=ET))
    assert monday_early["stale"] is False and monday_early["market_closed"] is True
    assert monday_early["age_s"] > 86400, "the age still counts the whole weekend"


def test_yesterdays_view_looked_current_at_the_open(tmp_path):
    """At 09:31 the last view on disk is from yesterday's 15:59. Its age in market seconds is
    tiny, so a naive check calls it fresh; it describes another session and is stale."""
    yesterday = dt.datetime(2026, 11, 3, 15, 59, 0, tzinfo=ET).isoformat()
    write_view(tmp_path, strategies_view(as_of=yesterday))
    body = served(tmp_path, NEXT_OPEN_PLUS)
    assert body["stale"] is True and "earlier session" in body["stale_why"]


def test_a_view_from_the_future_looked_fresh(tmp_path):
    """A writer on the wrong clock, or a hand-edited file. A negative age clamped to zero reads as
    "just now". Its age is unknown (``None``, not zero) and it is stale."""
    write_view(tmp_path, strategies_view(as_of=(IN_SESSION + dt.timedelta(minutes=10)).isoformat()))
    body = served(tmp_path)
    assert body["age_s"] is None and body["stale"] is True and "future" in body["stale_why"]
    # a few seconds of skew is not an alarm
    write_view(tmp_path, strategies_view(as_of=(IN_SESSION + dt.timedelta(seconds=5)).isoformat()))
    ssv._cache.clear()
    near = served(tmp_path)
    assert near["age_s"] == 0.0 and near["stale"] is False


def test_the_market_date_was_the_utc_date(tmp_path):
    """CLAUDE.md section 1: at 21:34 Eastern the UTC date is already tomorrow. A view written at
    15:59 ET on Tuesday and read at 21:34 ET (02:34 UTC Wednesday) is the same market day and the
    market is closed: not stale, and not "an earlier session"."""
    now = dt.datetime(2026, 11, 3, 21, 34, 0, tzinfo=ET)
    assert now.astimezone(dt.UTC).date() != now.date(), "premise"
    write_view(tmp_path, strategies_view(
        as_of=dt.datetime(2026, 11, 3, 15, 59, 0, tzinfo=ET).astimezone(dt.UTC).isoformat()))
    body = served(tmp_path, now.astimezone(dt.UTC))
    assert body["stale"] is False and body["stale_why"] == "market closed"
    # and the same trap on the "earlier session" rule: a view written Monday 21:00 ET (02:00 UTC
    # Tuesday) shares the UTC date of Tuesday 10:00 ET, and is still another market day
    monday = dt.datetime(2026, 11, 2, 21, 0, 0, tzinfo=ET)
    assert monday.astimezone(dt.UTC).date() == dt.date(2026, 11, 3), "premise"
    write_view(tmp_path, strategies_view(as_of=monday.isoformat()))
    ssv._cache.clear()
    body = served(tmp_path, dt.datetime(2026, 11, 3, 10, 0, 0, tzinfo=ET))
    assert body["stale"] is True and "earlier session" in body["stale_why"]


def test_the_calendar_could_not_answer_and_the_view_looked_current(tmp_path, monkeypatch):
    """When the exchange calendar raises, the reader cannot know whether the market is open. The
    strict rule then applies (the view is judged as if the session were open) and ``market_closed``
    is ``None``: unknown. Answering ``False`` from that branch (the market is closed, so nothing is
    ever stale) would let one calendar fault silence every stale alarm there is."""
    def broken(_day):
        raise RuntimeError("the calendar package could not load its schedule")

    monkeypatch.setattr(ssv, "session_for", broken)
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 600)))
    old = served(tmp_path)
    assert old["available"] is True and old["market_closed"] is None
    assert old["stale"] is True and old["stale_why"].startswith("The view is 600 s old")
    # an hour-old view after the close: the calendar cannot prove the market is closed, so it is stale
    after_close = dt.datetime(2026, 11, 3, 15, 59, 0, tzinfo=ET)
    write_view(tmp_path, strategies_view(as_of=after_close.isoformat()))
    ssv._cache.clear()
    late = served(tmp_path, AFTER_CLOSE)
    assert late["market_closed"] is None and late["stale"] is True
    # yesterday's view is another session whatever the calendar says
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION - dt.timedelta(days=1), 30)))
    ssv._cache.clear()
    yesterday = served(tmp_path)
    assert yesterday["market_closed"] is None and yesterday["stale"] is True
    assert "earlier session" in yesterday["stale_why"]
    # unknown is not an alarm by itself: a view 30 seconds old is still current
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 30)))
    ssv._cache.clear()
    fresh = served(tmp_path)
    assert fresh["market_closed"] is None and fresh["stale"] is False and fresh["stale_why"] == ""


def test_the_last_view_of_the_session_was_a_view_from_before_the_last_session(tmp_path):
    """With the market closed, the last view the bot wrote is the right thing to show, but only if
    it is the view of the session that closed last. After a day the bot was down (the host slept, a
    restart did not come back) the file holds an EARLIER session's view, and 'market closed, this is
    the last view of the session' told the operator that Monday's numbers were Tuesday's. The reader
    names both sessions and calls the view stale."""
    monday = dt.datetime(2026, 11, 2, 15, 59, 0, tzinfo=ET)
    tuesday = dt.datetime(2026, 11, 3, 15, 59, 0, tzinfo=ET)
    write_view(tmp_path, strategies_view(as_of=monday.isoformat()))
    body = served(tmp_path, AFTER_CLOSE)                       # Tuesday 17:00: Tuesday has closed
    assert body["market_closed"] is True and body["stale"] is True
    assert "earlier session" in body["stale_why"]
    assert "2026-11-02" in body["stale_why"] and "2026-11-03" in body["stale_why"]
    assert body["age_s"] == pytest.approx((AFTER_CLOSE - monday).total_seconds(), abs=1)
    # Tuesday's own view, read after the close, is the last view of the session: not stale
    write_view(tmp_path, strategies_view(as_of=tuesday.isoformat()))
    ssv._cache.clear()
    ok = served(tmp_path, AFTER_CLOSE)
    assert ok["market_closed"] is True and ok["stale"] is False and ok["stale_why"] == "market closed"


@pytest.mark.parametrize("view_at,now_at,stale", [
    # a normal Friday: the session that closed last is Friday's all weekend and until Monday's open
    ("2026-11-06T15:59", "2026-11-06T21:34", False),      # Friday evening (Saturday in UTC)
    ("2026-11-06T15:59", "2026-11-07T11:00", False),      # Saturday
    ("2026-11-06T15:59", "2026-11-09T07:00", False),      # Monday before the open
    ("2026-11-05T15:59", "2026-11-07T11:00", True),       # Thursday's view: Friday's is missing
    ("2026-11-05T15:59", "2026-11-09T07:00", True),
    # the morning before the open: the session that closed last is yesterday's
    ("2026-11-03T15:59", "2026-11-04T07:00", False),
    ("2026-11-02T15:59", "2026-11-04T07:00", True),
    # Thanksgiving 2026: Thursday 26 is closed and Friday 27 closes at 13:00
    ("2026-11-25T15:59", "2026-11-26T11:00", False),      # the holiday: Wednesday's is the last
    ("2026-11-24T15:59", "2026-11-26T11:00", True),       # Wednesday's is missing
    ("2026-11-25T15:59", "2026-11-27T13:30", True),       # Friday has closed (at 13:00): Wednesday's is old
    ("2026-11-27T12:59", "2026-11-27T13:30", False),      # Friday's own view, read after the early close
])
def test_the_session_that_closed_last_ignored_weekends_holidays_and_early_closes(
        tmp_path, view_at, now_at, stale):
    """Weekends, holidays and an early close decide which session closed last. The rule is the
    exchange calendar's, read in Eastern time (the route hands the reader a UTC clock)."""
    as_of = dt.datetime.fromisoformat(view_at).replace(tzinfo=ET)
    now = dt.datetime.fromisoformat(now_at).replace(tzinfo=ET).astimezone(dt.UTC)
    write_view(tmp_path, strategies_view(as_of=as_of.isoformat()))
    body = served(tmp_path, now)
    assert body["market_closed"] is True, "premise: the market is closed at this clock"
    assert body["stale"] is stale, (view_at, now_at, body["stale_why"])
    if stale:
        assert "earlier session" in body["stale_why"]
    else:
        assert body["stale_why"] == "market closed"


def test_an_unknown_last_closed_session_was_treated_as_the_views_own(tmp_path, monkeypatch):
    """The market is closed, but the calendar finds no session that closed within its look-back
    (every day it is asked about is a holiday). Which session the view belongs to is then unknown,
    and unknown takes the strict rule: Friday's view read on Saturday is another market date."""
    monkeypatch.setattr(ssv, "session_for", lambda _day: None)
    friday = dt.datetime(2026, 11, 6, 15, 59, 0, tzinfo=ET)
    write_view(tmp_path, strategies_view(as_of=friday.isoformat()))
    body = served(tmp_path, SATURDAY)
    assert body["market_closed"] is True
    assert body["stale"] is True and "earlier session" in body["stale_why"]


# ======================================================================= the 54 boxes
def test_the_boxes_did_not_total_54(tmp_path):
    """54 = 50 gallery entries + the bot's own 4, grouped 4 + 18 + 12 + 15 + 5. The reader counts
    what the view carries against that, so a short or long view is SAID to be short or long."""
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 5)))
    counts = served(tmp_path)["box_counts"]
    assert counts["expected"] == {"total": 54, "bot": 4, "ADAPT": 18, "SAME_AS": 12, "NA": 15,
                                  "METHOD": 5}
    assert counts["received"] == {"total": 54, "bot": 4, "ADAPT": 18, "SAME_AS": 12, "NA": 15,
                                  "METHOD": 5, "other": 0}
    assert counts["complete"] is True and counts["problems"] == []
    assert len(SS_GALLERY_IDS) == 50 and len(SS_BOTS) == 4


def test_a_short_view_was_called_complete(tmp_path):
    view = strategies_view(as_of=_ago(IN_SESSION, 5))
    view["boxes"] = [b for b in view["boxes"] if b["id"] not in ("O01", "O02", "W13")]
    write_view(tmp_path, view)
    counts = served(tmp_path)["box_counts"]
    assert counts["complete"] is False and counts["received"]["total"] == 51
    text = " ".join(counts["problems"])
    assert "ADAPT: the view carries 16 boxes" in text and "expects 18" in text
    assert "NA: the view carries 14 boxes" in text
    assert "the view carries 51 boxes, the page expects 54" in text


def test_a_box_listed_twice_or_without_an_id_or_a_group_was_counted_once(tmp_path):
    view = strategies_view(as_of=_ago(IN_SESSION, 5))
    view["boxes"].append(dict(view["boxes"][0]))                       # O01 again
    view["boxes"].append({"kind": "gallery", "title": "no id", "decision": "ADAPT"})
    view["boxes"].append({"id": "X99", "kind": "gallery", "decision": "MAYBE"})
    view["boxes"].append("not a box")
    view["boxes"].append(None)
    write_view(tmp_path, view)
    body = served(tmp_path)
    counts = body["box_counts"]
    assert counts["complete"] is False
    text = " ".join(counts["problems"])
    assert "box id O01 appears 2 times" in text
    assert "no id" in text or "carry no id" in text
    assert "no known group" in text
    assert "2 entries in the box list are not boxes" in text
    assert all(isinstance(b, dict) for b in body["boxes"]), "a non-box reached the page"
    assert counts["received"]["other"] == 1


def test_a_gallery_box_called_itself_a_bot_box(tmp_path):
    """``kind`` decides the bot group; a gallery entry whose decision is ``bot`` (not a decision
    the design has) is "no known group", not a fifth bot box."""
    view = strategies_view(as_of=_ago(IN_SESSION, 5))
    view["boxes"][0]["decision"] = "bot"
    write_view(tmp_path, view)
    received = served(tmp_path)["box_counts"]["received"]
    assert received["bot"] == 4 and received["other"] == 1


def test_the_real_catalogue_did_not_draw_54_boxes_on_the_page(tmp_path):
    """Catalogue, view, reader and page, end to end. The boxes are built from the REAL catalogue
    the way the live stage builds them (every entry's fields, then the bot's own four), so a field
    the catalogue names differently, a decision the page does not know, or a bot tab that is not a
    tab shows up here. Skipped until the catalogue module (group G1) is in the tree."""
    catalog = pytest.importorskip("tbot.shadow_learning.strategy_space.catalog")
    boxes = []
    for entry in catalog.CATALOG:
        box = {"id": entry.id, "kind": "gallery", "title": entry.title,
               "source_url": entry.source_url, "source_file": entry.source_file,
               "source_lines": entry.source_lines, "logic": entry.gallery_logic,
               "bars": entry.gallery_bars, "instrument": entry.gallery_instrument,
               "real_signal": entry.real_signal, "decision": entry.decision,
               "strategy_id": entry.strategy_id, "reason": entry.reason,
               "relevance": entry.relevance, "sides": {}}
        if entry.strategy_id is not None:
            box["sides"] = {side: strategies_payload()["boxes"][0]["sides"]["call"]
                            for side in ("call", "put")}
        boxes.append(box)
    for bot in catalog.BOT_STRATEGIES:
        boxes.append({"id": bot.id, "kind": "bot", "title": bot.title, "logic": bot.logic,
                      "endpoint": bot.endpoint, "tab": bot.tab})
    view = strategies_view(as_of=_ago(IN_SESSION, 20))
    view["boxes"] = boxes
    body = served_body(tmp_path, view)
    assert body["box_counts"]["complete"] is True, body["box_counts"]["problems"]
    out = go(tmp_path, page_routes(body))["sp-boxes"]["h"]
    assert len(re.findall(r'data-box="', out)) == 54
    assert re.findall(r'<h3 class="spgh">([^<]*)</h3>', out) == [
        "Bot&#39;s own (4)", "Adapted (18)", "Same as (12)", "Not applicable (15)", "Method (5)"]
    links = NAV_LINK.findall(out)
    assert [a for a, _b in links] == [bot.tab for bot in catalog.BOT_STRATEGIES]
    assert all(a == b and a in TABS for a, b in links)


# ======================================================================= cheap, and read-only
def test_the_view_was_reparsed_on_every_poll(tmp_path, monkeypatch):
    """The page polls every 5 s and the handler shares the GIL with trading: one ``stat`` per
    request, one parse per change of the file."""
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 5)))
    real_loads, calls = json.loads, []

    def counting(*a, **k):
        calls.append(1)
        return real_loads(*a, **k)

    monkeypatch.setattr(ssv.json, "loads", counting)
    for _ in range(25):
        assert served(tmp_path)["available"] is True
    assert len(calls) == 1, f"{len(calls)} parses for 25 requests"
    # a broken file is cached too: parsed once, however often it is asked for
    write_view(tmp_path, raw="{ broken")
    for _ in range(10):
        assert served(tmp_path)["available"] is False
    assert len(calls) == 2


def test_a_rewritten_view_was_served_from_the_cache(tmp_path):
    """The writer replaces the file atomically (a new inode). A reader that kept the old content
    until restart would show a frozen view while claiming a fresh one.

    The new file here has the same size (one digit for another, not ``true`` for ``false``), the
    same keys and the same modification time as the old one, so the INODE is the only thing that
    differs. A reader that left the inode out of the file's identity (modification time and size
    alone) served the old content, and this test, which flipped a boolean and so changed the size
    by a byte, could not see it."""
    path = write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 5)))
    assert served(tmp_path)["selector"]["fires_today"] == 1
    before = path.stat()
    changed = strategies_view(as_of=_ago(IN_SESSION, 5))
    changed["selector"]["fires_today"] = 2
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(changed), encoding="utf-8")
    os.utime(tmp, ns=(before.st_atime_ns, before.st_mtime_ns))          # even the same mtime
    os.replace(tmp, path)
    after = path.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns), \
        "premise: the replacement must differ from the old file in its inode and nothing else"
    assert after.st_ino != before.st_ino, "premise: a replaced file is a new inode"
    assert served(tmp_path)["selector"]["fires_today"] == 2
    # and a file that disappears is "not written yet", not the last good view
    path.unlink()
    assert served(tmp_path)["available"] is False


def test_the_strategies_reader_wrote_to_disk(tmp_path):
    """CLAUDE.md section 7: read-only. Reading changes nothing under the data directory, and the
    module contains no call that could (checked on its syntax tree, not on a grep)."""
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 5)))
    before = sorted((p.relative_to(tmp_path).as_posix(), p.stat().st_mtime_ns, p.stat().st_size)
                    for p in tmp_path.rglob("*"))
    for _ in range(3):
        served(tmp_path)
        client_for(tmp_path).get("/api/strategies")
    after = sorted((p.relative_to(tmp_path).as_posix(), p.stat().st_mtime_ns, p.stat().st_size)
                   for p in tmp_path.rglob("*"))
    assert before == after
    tree = ast.parse(Path(ssv.__file__).read_text(encoding="utf-8"))
    forbidden = {"write_text", "write_bytes", "unlink", "rename", "replace", "mkdir", "touch",
                 "rmdir", "remove", "truncate", "write", "writelines", "dump", "system", "Popen"}
    called = {n.func.attr for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & forbidden, sorted(called & forbidden)
    opens = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "open"]
    assert not opens, "the reader opens files itself instead of reading bytes"


def _shape(value):
    """The structure of a JSON value: keys and scalar types, not the values (times differ)."""
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return sorted({json.dumps(_shape(v), sort_keys=True) for v in value})
    return type(value).__name__


def test_the_synthetic_served_body_drifted_from_the_real_one(tmp_path):
    """The shared browser fixture (``tests/ui7_routes.strategies_payload``) is written by hand.
    This keeps it the shape the reader really serves, so the page tests that use it prove
    something about the real route."""
    write_view(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 20)))
    real = served(tmp_path)
    fake = strategies_payload(as_of=_ago(IN_SESSION, 20), age_s=20.0)
    assert set(real) == set(fake)
    assert real["box_counts"] == fake["box_counts"]
    assert _shape(real) == _shape(fake)
    for key in ("available", "stale", "stale_why", "market_closed", "cycle_seconds", "age_s"):
        assert type(real[key]) is type(fake[key]), key
    assert in_session_routes()["/api/strategies"]["available"] is True


def test_the_reader_counted_boxes_the_catalogue_does_not_have():
    """The page promises 54 boxes. When the catalogue module (group G1) exists, its own counts
    must be the ones the reader expects, or the page would call a complete view incomplete."""
    catalog = pytest.importorskip("tbot.shadow_learning.strategy_space.catalog")
    from collections import Counter

    by_decision = Counter(e.decision for e in catalog.CATALOG)
    assert len(catalog.CATALOG) == 50
    for decision in ("ADAPT", "SAME_AS", "NA", "METHOD"):
        assert by_decision[decision] == ssv.EXPECTED_BOXES[decision], decision
    assert len(catalog.BOT_STRATEGIES) == ssv.EXPECTED_BOXES["bot"]
    assert {b.id for b in catalog.BOT_STRATEGIES} == {m[0] for m in SS_BOTS}


# =============================================================================================
# The page: the SERVED script, run in node against the fake DOM, reading back what it drew.
# =============================================================================================
SP_IDS = ["t-sp", "sp-asof", "sp-head", "sp-now", "sp-rank", "sp-boxes", "sp-note"]
READ_ALL = ("__out=Object.fromEntries(" + js(SP_IDS) + ".map(i=>[i,{t:__els[i].textContent,"
            "h:__els[i].innerHTML,k:__els[i].className}]));")
TABS = ("paper", "shadow", "llm-council", "data")
# UI-8 step 1 (2026-11-05): twelve tabs down to two; 8 Nov 2026 added two more, deliberately,
# on top of that cut (LLM Council, Data) -- not a regrowth of the twelve it removed.
EVIL = "<img src=x onerror=alert(1)>"
EVIL_SCRIPT = "<script>alert(1)</script>"
EVIL_ATTR = '" autofocus onfocus="alert(1)'
NAV_LINK = re.compile(r'<a data-tab="([^"]*)" href="#([^"]*)">')


def plain(html_text: str) -> str:
    """What a reader sees: tags gone, entities decoded, whitespace collapsed."""
    import html as htmllib
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", html_text))).strip()


def go(tmp_path, routes: dict, body: str = READ_ALL, *, pre: str = ""):
    """Answer ``fetch`` from ``routes``, run ``pre``, refresh once, then ``body`` (sets ``__out``)."""
    return run_page(f"__responses={js(routes)};\n{pre}\nawait refresh();\n{body}", tmp_path=tmp_path)


def page_routes(strategies: dict | None = "default", **over) -> dict:
    routes = in_session_routes()
    if strategies != "default":
        if strategies is None:
            del routes["/api/strategies"]
        else:
            routes["/api/strategies"] = strategies
    routes.update(over)
    return routes


def box_html(boxes_html: str, box_id: str) -> str:
    """The markup of one box, from its opening tag to the start of the next box or heading."""
    start = boxes_html.index(f'data-box="{box_id}"')
    start = boxes_html.rfind('<div class="spbox', 0, start + 1)
    nxt = [i for i in (boxes_html.find('<div class="spbox', start + 10),
                       boxes_html.find('<h3 class="spgh"', start + 10)) if i != -1]
    return boxes_html[start:min(nxt) if nxt else len(boxes_html)]


def served_body(data_dir: Path, view: dict, now: dt.datetime = IN_SESSION) -> dict:
    """The body the route serves for ``view``: the real reader, so reader and page are tested together."""
    write_view(data_dir, view)
    ssv._cache.clear()
    return served(data_dir, now)


# ---------------------------------------------------------------------------- escaping
def test_the_tab_rendered_unescaped_strategy_text(tmp_path):
    """A strategy's title, logic, reason, source, bars, instrument, reading, evidence note and
    every other string comes from a file this page did not write (a catalogue, a bot, a feed
    through the bot). One title with a script tag in it would run in the operator's browser, and
    the page is reachable through a public tunnel. Every such string is escaped, in the tab's
    seven places, in the bot boxes too, and a tab name that is not one of this page's tabs never
    becomes a link."""
    p = strategies_payload()
    for b in p["boxes"]:
        b["title"] = EVIL_SCRIPT + str(b["id"])
        b["logic"] = EVIL
        if b["kind"] == "gallery":
            b.update(reason=EVIL, source_url=EVIL, bars=EVIL, instrument=EVIL, relevance=EVIL)
            for side in b["sides"].values():
                side["reading"].update(refused=EVIL, note=EVIL, values={EVIL: EVIL})
                side["evidence"].update(note=EVIL, units=EVIL, tier=EVIL, status=EVIL,
                                        window_first=EVIL, window_last=EVIL)
                side["shadow"]["last"] = EVIL
        else:
            b["tab"] = EVIL
    p["boxes"][19]["id"] = EVIL_ATTR                                   # an attribute break-out
    p["ranking"][0].update(strategy_id=EVIL, tier=EVIL, status=EVIL, side=EVIL)
    p["selector"].update(last_no_pick=EVIL, last_pick=EVIL, open_lot=EVIL)
    p["possible_buys"] = {
        "call": {"occ": EVIL, "expiry": EVIL, "strike": EVIL, "ask": EVIL, "bid": EVIL,
                 "delta": EVIL},
        "put": {"none": EVIL}}
    p["evidence"].update(note=EVIL, git_sha=EVIL, status=EVIL, generated_at=EVIL)
    p.update(mode=EVIL, market_date=EVIL, stale=True, stale_why=EVIL)
    routes = page_routes(
        p,
        **{"/api/opening_drive": {"available": True, "stale": False, "market_closed": False,
                                  "fires": True, "direction": EVIL, "move": 0.01, "why": EVIL,
                                  "in_window": True},
           "/api/long_term": {"available": True, "enabled": True, "n_open": 0,
                              "n_closed_trades": 0, "label": EVIL},
           "/api/signals": {"available": False, "note": EVIL,
                            "desk": {"line": EVIL, "at": None, "age_s": None}}})
    routes["/api/macd_rsi"]["state"]["open_position"] = EVIL
    out = go(tmp_path, routes)
    for name in SP_IDS:
        h = out[name]["h"]
        assert "<img" not in h and "<script" not in h.lower(), f"#{name} printed markup"
        assert 'onfocus="alert' not in h, f"#{name} let a value break out of an attribute"
    boxes = out["sp-boxes"]["h"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in boxes, "the escaped title is not shown"
    assert "&lt;img src=x onerror=alert(1)&gt;" in boxes
    assert "&lt;img src=x onerror=alert(1)&gt;" in out["sp-now"]["h"]
    assert "&lt;img src=x onerror=alert(1)&gt;" in out["sp-rank"]["h"]
    assert "&lt;img src=x onerror=alert(1)&gt;" in out["sp-head"]["h"]
    links = NAV_LINK.findall(boxes)
    assert len(links) == 4 and boxes.count("<a ") == 4, "a link other than the four nav links"
    assert all(a == b and a in TABS for a, b in links), links
    # the same view with nothing but the view's own text poisoned reaches the same four defaults
    assert [a for a, _b in links] == ["paper", "paper", "paper", "shadow"]


# ---------------------------------------------------------------------------- no control
def test_the_page_offered_a_control(tmp_path):
    """CLAUDE.md section 7. In every state the tab can be in, what it draws holds no button,
    form, input, select, textarea or event-handler attribute, and the only links are navigation
    links (a data-tab and a hash that name the same tab)."""
    answered = strategies_payload()
    states = {
        "answered": page_routes(answered),
        "did not answer": page_routes(None),
        "not available": page_routes({"available": False, "note": "no view yet"}),
        "stale": page_routes(strategies_payload(stale=True, stale_why="old", age_s=900.0)),
    }
    forbidden = ("<button", "<form", "<input", "<select", "<textarea", "contenteditable")
    for what, routes in states.items():
        out = go(tmp_path, routes)
        for name in SP_IDS:
            h = out[name]["h"]
            low = h.lower()
            assert not any(tag in low for tag in forbidden), (what, name)
            assert not re.search(r"<[a-zA-Z][^<>]*?\son[a-z]+\s*=", h), (what, name)
            for a, b in NAV_LINK.findall(h):
                assert a == b and a in TABS, (what, a, b)
            assert h.count("<a ") == len(NAV_LINK.findall(h)), (what, name)
    # and the markup of the panel itself, from the file -- UI-8 step 1 (2026-11-05) folded the
    # Strategies tab into Shadow/Learning as a collapsed drill-down, so there is no pane-strategies
    # any more; the strategy_space section (sp-head/sp-now/sp-rank/sp-boxes) is the stable anchor.
    page = INDEX.read_text(encoding="utf-8")
    pane = page[page.index('id="sp-head"'):page.index("</main>")]
    pane = re.sub(r"<!--.*?-->", "", pane, flags=re.S)
    assert not any(tag in pane.lower() for tag in forbidden)
    assert "<a " not in pane and " onclick" not in pane


# ---------------------------------------------------------------------------- lazy drawing
def test_the_strategies_tab_drew_while_closed(tmp_path):
    """The active tab and Paper Trading are drawn each poll (UI-8 step 1, 2026-11-05: Paper
    Trading is the tab that is always drawn, in the role Home used to hold); the rest wait to be
    opened and are then drawn from the reads already in hand. Opening this tab makes no request
    of its own. The strategy_space grid now folds into Shadow/Learning as a collapsed drill-down,
    but a collapsed <details> still has its content in the DOM and still gets drawn normally."""
    pre = "window.location={hash:'#paper'}; applyTab();"
    body = """
const ids=__IDS__;
const size=()=>Object.fromEntries(ids.map(i=>[i,(__els[i].innerHTML||__els[i].textContent||'').length]));
const before=size();
const n0=Object.values(__fetches).reduce((a,b)=>a+b,0);
window.location={hash:'#shadow'}; onHashChange();
const n1=Object.values(__fetches).reduce((a,b)=>a+b,0);
__out={before, after:size(), cur:currentTab, requests:n1-n0};""".replace("__IDS__", js(SP_IDS))
    out = go(tmp_path, page_routes(), body, pre=pre)
    assert all(v == 0 for v in out["before"].values()), f"drawn while closed: {out['before']}"
    assert out["cur"] == "shadow"
    assert all(v > 0 for v in out["after"].values()), f"not drawn when opened: {out['after']}"
    assert out["requests"] == 0, "opening the tab made a request"


# ---------------------------------------------------------------------------- the 54 boxes
def test_the_boxes_did_not_total_54_on_the_page(tmp_path):
    """The reader hands the page a complete 54-box view; the page draws all 54, each once, in five
    groups headed with their counts, and says nothing is missing. (Reader and page together: the
    body is what the real reader serves for the file.)"""
    body = served_body(tmp_path, strategies_view(as_of=_ago(IN_SESSION, 20)))
    out = go(tmp_path, page_routes(body))
    boxes = out["sp-boxes"]["h"]
    ids = re.findall(r'data-box="([^"]+)"', boxes)
    assert len(ids) == 54 and len(set(ids)) == 54
    assert set(ids) == set(SS_GALLERY_IDS) | {m[0] for m in SS_BOTS}
    assert re.findall(r'<h3 class="spgh">([^<]*)</h3>', boxes) == [
        "Bot&#39;s own (4)", "Adapted (18)", "Same as (12)", "Not applicable (15)", "Method (5)"]
    text = plain(boxes)
    assert "54 boxes of 54 expected: Bot's own 4 · Adapted 18 · Same as 12 · Not applicable 15 · Method 5." in text
    assert "not complete" not in text
    # each group holds the boxes of its own decision
    groups = re.split(r'<h3 class="spgh">', boxes)[1:]
    adapted = groups[1]
    assert len(re.findall(r'class="spbox sp-d-ADAPT"', adapted)) == 18
    assert len(re.findall(r'class="spbox sp-d-SAME_AS"', groups[2])) == 12
    assert len(re.findall(r'class="spbox sp-d-NA"', groups[3])) == 15
    assert len(re.findall(r'class="spbox sp-d-METHOD"', groups[4])) == 5
    assert len(re.findall(r'class="spbox sp-bot"', groups[0])) == 4


def test_a_short_view_drew_as_if_it_were_whole(tmp_path):
    """Two adapted boxes and one method box are missing from the file. The page draws 51, heads the
    groups with how short they are and says the view is not complete: it does not quietly total 51
    as if that were the design."""
    view = strategies_view(as_of=_ago(IN_SESSION, 20))
    view["boxes"] = [b for b in view["boxes"] if b["id"] not in ("O01", "O02", "WF03")]
    view["boxes"].append({"id": "X1", "kind": "gallery", "title": "mystery", "decision": "MAYBE"})
    out = go(tmp_path, page_routes(served_body(tmp_path, view)))
    boxes = out["sp-boxes"]["h"]
    assert re.findall(r'<h3 class="spgh">([^<]*)</h3>', boxes) == [
        "Bot&#39;s own (4)", "Adapted (16 of 18)", "Same as (12)", "Not applicable (15)",
        "Method (4 of 5)", "Unclassified (1)"]
    text = plain(boxes)
    assert "52 boxes of 54 expected" in text
    assert "The view is not complete." in text and "ADAPT: the view carries 16 boxes" in text
    assert len(re.findall(r'data-box="', boxes)) == 52, "a box vanished or was invented"


def test_a_box_said_nothing_when_the_endpoint_404ed(tmp_path):
    """The old API before a restart answers 404 for /api/strategies (``get`` gives ``null``). The
    tab says so plainly, names all 54 boxes and says so in each; the bot's own four are still
    drawn from the reads that did answer. Nothing is blank."""
    out = go(tmp_path, page_routes(None))
    for name in SP_IDS:
        assert out[name]["t"] or out[name]["h"], f"#{name} is blank"
    assert "did not answer" in plain(out["sp-head"]["h"]) and "did not answer" in plain(out["sp-now"]["h"])
    assert "did not answer" in plain(out["sp-rank"]["h"])
    assert out["t-sp"]["t"] == "no reading" and "dead" in out["sp-asof"]["k"].split()
    boxes = out["sp-boxes"]["h"]
    ids = re.findall(r'data-box="([^"]+)"', boxes)
    assert len(ids) == 54 and set(ids) == set(SS_GALLERY_IDS) | {m[0] for m in SS_BOTS}
    cards = re.findall(r'class="spbox spmiss" data-box="([^"]+)"><b>[^<]*</b> <span class="spl muted">([^<]*)</span>', boxes)
    assert len(cards) == 50 and all(msg == "did not answer" for _id, msg in cards)
    assert "/api/strategies did not answer" in plain(boxes)
    for bot_id, _t, _l, _e, tab in SS_BOTS:
        bot = box_html(boxes, bot_id)
        assert f'<a data-tab="{tab}" href="#{tab}">' in bot, bot_id
    assert out["sp-note"]["t"], "the read-only note is missing"


def test_a_box_said_nothing_when_the_view_was_not_available(tmp_path):
    note = "the strategy space has not written a view yet: there is no view.json under the data directory"
    out = go(tmp_path, page_routes({"available": False, "note": note, "cycle_seconds": 60.0}))
    assert out["t-sp"]["t"] == "not available" and "warn" in out["sp-asof"]["k"].split()
    for name in ("sp-head", "sp-now", "sp-rank", "sp-boxes"):
        assert note in plain(out[name]["h"]), name
    cards = re.findall(r'class="spbox spmiss" data-box="[^"]+"><b>[^<]*</b> <span class="spl muted">([^<]*)</span>',
                       out["sp-boxes"]["h"])
    assert len(cards) == 50 and set(cards) == {"not available"}


def test_a_view_whose_boxes_were_not_a_list_drew_the_tab(tmp_path):
    out = go(tmp_path, page_routes({**strategies_payload(), "boxes": "fifty-four"}))
    assert "spmiss" in out["sp-boxes"]["h"] and "failed to draw" not in out["sp-boxes"]["h"]


# ---------------------------------------------------------------------------- stale is visible
def test_a_stale_view_looked_fresh_on_the_page(tmp_path):
    """A stale view is dimmed, says STALE in the tag, the caption, "now" and the boxes, and says why;
    a fresh one carries none of that; a view read after the close is the last of the session and is
    not called stale."""
    stale = go(tmp_path, page_routes(strategies_payload(
        stale=True, stale_why="The view is 900 s old, more than 3 cycles of 60 s.", age_s=900.0)))
    assert stale["t-sp"]["t"].startswith("STALE · ")
    cap = stale["sp-asof"]
    assert cap["t"].startswith("STALE. As of ") and "(15 min ago)" in cap["t"]
    assert "The view is 900 s old, more than 3 cycles of 60 s. Nothing below is current." in cap["t"]
    assert ".." not in cap["t"], "a full stop was written twice"
    assert "dead" in cap["k"].split()
    for name in ("sp-now", "sp-boxes"):
        assert "STALE." in plain(stale[name]["h"]) and "spstale" in stale[name]["k"], name
    assert "spstale" in stale["sp-rank"]["k"]

    fresh = go(tmp_path, page_routes())
    assert "STALE" not in fresh["t-sp"]["t"] + fresh["sp-asof"]["t"]
    assert fresh["sp-asof"]["k"] == "cap" and fresh["sp-asof"]["t"].endswith("(20 s ago).")
    assert all("STALE" not in plain(fresh[n]["h"]) for n in ("sp-now", "sp-rank", "sp-boxes"))
    assert all("spstale" not in fresh[n]["k"] for n in ("sp-now", "sp-rank", "sp-boxes"))

    closed = go(tmp_path, page_routes({**strategies_payload(stale_why="market closed",
                                                             age_s=3600.0), "market_closed": True}))
    text = closed["sp-asof"]["t"]
    assert "The market is closed. This is the last view of the session." in text
    assert "(1 h ago)" in text and "STALE" not in text and closed["sp-asof"]["k"] == "cap"


def test_an_earlier_sessions_view_was_called_the_last_view_of_the_session_on_the_page(tmp_path):
    """The bot was down all Tuesday; at 17:00 the file still holds Monday's view. The reader (the
    real one, here) calls it stale and names both sessions, and the page says STALE where a reader
    looks first. It must not say 'This is the last view of the session', which is Tuesday's."""
    monday = dt.datetime(2026, 11, 2, 15, 59, 0, tzinfo=ET)
    body = served_body(tmp_path, strategies_view(as_of=monday.isoformat()), AFTER_CLOSE)
    assert body["market_closed"] is True and body["stale"] is True, "premise"
    out = go(tmp_path, page_routes(body))
    cap = out["sp-asof"]
    assert cap["t"].startswith("STALE. As of ") and "dead" in cap["k"].split()
    assert "earlier session" in cap["t"] and "2026-11-03" in cap["t"], cap["t"]
    assert "last view of the session" not in cap["t"] and ".." not in cap["t"]
    assert out["t-sp"]["t"].startswith("STALE · ")
    assert "spstale" in out["sp-boxes"]["k"] and "STALE." in plain(out["sp-now"]["h"])


# ---------------------------------------------------------------------------- honest numbers
def test_an_insufficient_side_showed_a_mean_as_a_finding(tmp_path):
    """CLAUDE.md section 5: below the sample floor a statistic is INSUFFICIENT and shows its raw
    count and nothing else. Even if the writer hands over a mean, a bound and a score for a side
    with 12 trades, the page does not print them, and shadow results below 30 are counts."""
    p = strategies_payload()
    leak = {"mean": 9.87, "sd": 41.0, "bound": 6.54, "score": 0.777, "folds_positive": 5,
            "folds_counted": 5}
    for b in p["boxes"]:
        for side in (b.get("sides") or {}).values():
            if side["evidence"]["status"] == "INSUFFICIENT":
                side["evidence"].update(n=12, tier="underlying", units="bp", **leak)
    p["ranking"].append({"strategy_id": "S-LEAK", "side": "put", "status": "INSUFFICIENT",
                         "tier": "underlying", "n": 12, "score": 0.777, "fired_now": True})
    out = go(tmp_path, page_routes(p))
    boxes, rank = plain(out["sp-boxes"]["h"]), plain(out["sp-rank"]["h"])
    for leaked in ("9.87", "6.54", "0.777", "5 of 5"):
        assert leaked not in boxes, f"{leaked!r} shown for an insufficient side"
    thin = plain(box_html(out["sp-boxes"]["h"], "O02"))              # both sides INSUFFICIENT
    assert "n 12 of 30 needed" in thin and "INSUFFICIENT" in thin
    assert not re.search(r"\b(mean|bound|score|folds) ", thin), thin
    assert "0.777" not in rank and "S-LEAK PUT INSUFFICIENT underlying 12 — firing now" in rank
    # the two sides that HAVE earned a verdict do show theirs
    assert "mean 8.100" in boxes and "bound 1.200" in boxes and "folds 4 of 5 positive" in boxes
    assert "0.310" in rank
    assert "counts, not findings: 3 of 30 closed" in boxes


def _thin_payload(min_trades="absent", n=40, closed=40) -> dict:
    """Every INSUFFICIENT side has ``n`` trades and ``closed`` closed shadow trades; none is
    eligible or firing. The view states ``min_trades`` in its evidence header unless it is "absent"."""
    p = strategies_payload()
    if min_trades != "absent":
        p["evidence"]["min_trades"] = min_trades
    for b in p["boxes"]:
        for side in (b.get("sides") or {}).values():
            if side["evidence"]["status"] == "INSUFFICIENT":
                side["evidence"].update(n=n, tier="underlying", units="bp")
                side["shadow"].update(closed=closed)
    p["ranking"] = [r for r in p["ranking"] if r["status"] != "ELIGIBLE"]
    return p


def test_the_page_hard_coded_the_sample_floor(tmp_path):
    """The floor is configurable (``strategy_space_min_trades``, 30 to 500) and the view states the
    one in force in its evidence header (``evidence.min_trades``). With it at 50 a side with 40
    trades is INSUFFICIENT, and a page that knew only '30' printed 'n 40' with no 'needed' beside it
    and left a shadow count of 40 unlabelled. A floor the view does not state, or states below the
    design's 30 or as something that is not a number, is 30: a file cannot lower the floor."""
    out = go(tmp_path, page_routes(_thin_payload(50)))
    thin = plain(box_html(out["sp-boxes"]["h"], "O02"))                 # both sides INSUFFICIENT
    assert thin.count("n 40 of 50 needed") == 2, thin
    assert thin.count("counts, not findings: 40 of 50 closed") == 2, thin
    assert "No side is eligible or firing. " + GATE_SENTENCE in plain(out["sp-rank"]["h"])
    assert "until it has 50 or more trades and a bound above zero" in plain(out["sp-rank"]["h"])
    assert "Counts below 50 are counts, not findings." in out["sp-note"]["t"]
    # the view states nothing: the design's 30 (a side with 40 trades needs nothing more to be judged)
    default = go(tmp_path, page_routes(_thin_payload()))
    quiet = plain(box_html(default["sp-boxes"]["h"], "O02"))
    assert "n 40" in quiet and "needed" not in quiet and "counts, not findings" not in quiet
    assert "until it has 30 or more trades" in plain(default["sp-rank"]["h"])
    assert "Counts below 30 are counts, not findings." in default["sp-note"]["t"]
    # a floor that is not one
    for junk in (0, 10, 29.9, -5, "50", None, True, [50], {"a": 50}):
        out = go(tmp_path, page_routes(_thin_payload(junk)))
        text = plain(box_html(out["sp-boxes"]["h"], "O02"))
        assert "needed" not in text, junk
        assert "Counts below 30 are counts, not findings." in out["sp-note"]["t"], junk
    # and the page does not wait for a view: with no answer at all the note still names 30
    gone = go(tmp_path, page_routes(None))
    assert "Counts below 30 are counts, not findings." in gone["sp-note"]["t"]


def test_a_verdict_was_drawn_for_a_side_below_the_floor(tmp_path):
    """CLAUDE.md section 5: a statistic below its sample floor is INSUFFICIENT, never a finding. A
    writer that says ELIGIBLE (or NEGATIVE) for a side with 7 trades, or with no stated n, or below
    a floor of 50 the view states, has drawn a verdict the sample cannot support. The page prints
    the word as the writer sent it, says it is not credited and why, shows no mean, bound or score,
    gives the side no place in the ranking, and does not count it in 'rank k of N'."""
    p = strategies_payload()
    o15 = next(b for b in p["boxes"] if b["id"] == "O15")["sides"]["call"]["evidence"]
    o15["n"] = 7
    for r in p["ranking"]:
        if (r["strategy_id"], r["side"]) == ("S-RSI30M5", "call"):
            r["n"] = 7
    out = go(tmp_path, page_routes(p))
    boxes = out["sp-boxes"]["h"]
    call = plain(box_html(boxes, "O15")).split("PUT side")[0]
    assert "NOT CREDITED: the view says ELIGIBLE but n 7 is below the floor of 30" in call, call
    assert "n 7 of 30 needed" in call and "not ranked" in call
    for shown in ("mean 8.100", "bound 1.200", "score 0.310", "folds 4 of 5"):
        assert shown not in call, shown
    assert '<span class="spst sp-ok">ELIGIBLE</span>' not in box_html(boxes, "O15").split("PUT side")[0]
    rows = re.findall(r"<tr>(.*?)</tr>", out["sp-rank"]["h"])
    first, second = plain(rows[0]), plain(rows[1])
    assert first.startswith("— S-RSI30M5") and "NOT CREDITED" in first and "0.310" not in first
    assert second.startswith("1 S-SMA2050D") and "0.120" in second, "the next side takes the place"
    o06 = plain(box_html(boxes, "O06")).split("PUT side")[1]          # same as S-SMA2050D
    assert "rank 1 of 1" in o06, "an uncredited side was counted in the size of the ranking"
    # a verdict the sample cannot be checked against, and NEGATIVE with too few trades
    for status, n, why in (("ELIGIBLE", None, "gives no n to check it against the floor of 30"),
                           ("NEGATIVE", 7, "n 7 is below the floor of 30"),
                           ("ELIGIBLE", 29, "n 29 is below the floor of 30")):
        p = strategies_payload()
        next(b for b in p["boxes"] if b["id"] == "O15")["sides"]["call"]["evidence"].update(
            status=status, n=n)
        text = plain(box_html(go(tmp_path, page_routes(p))["sp-boxes"]["h"], "O15")).split("PUT side")[0]
        assert f"NOT CREDITED: the view says {status} but {why}" in text, (status, n, text)
        assert "mean 8.100" not in text and "bound 1.200" not in text, (status, n)
    # exactly at the floor is credited; the same n under a floor of 50 the view states is not
    p = strategies_payload()
    next(b for b in p["boxes"] if b["id"] == "O15")["sides"]["call"]["evidence"]["n"] = 30
    at_floor = plain(box_html(go(tmp_path, page_routes(p))["sp-boxes"]["h"], "O15")).split("PUT side")[0]
    assert "NOT CREDITED" not in at_floor and "mean 8.100" in at_floor and "rank 1 of 2" in at_floor
    p["evidence"]["min_trades"] = 50
    below = plain(box_html(go(tmp_path, page_routes(p))["sp-boxes"]["h"], "O15")).split("PUT side")[0]
    assert "n 30 is below the floor of 50" in below and "mean 8.100" not in below


def test_a_missing_value_was_drawn_as_zero(tmp_path):
    """Unknown is not zero: a number the view does not carry is a dash and a stated unknown, in the
    readings, the evidence, the shadow results, the buys and the selector."""
    p = strategies_payload()
    o15 = next(b for b in p["boxes"] if b["id"] == "O15")
    call = o15["sides"]["call"]
    call["reading"].update(fired=None, bar_end=None, values={"rsi": None, "close": float("nan")})
    call["evidence"].update(n=None, mean=None)
    call["shadow"].update(open=None, closed=None, wins=None, pnl_sum=None)
    p["selector"].update(fires_today=None, cap=None)
    p["possible_buys"]["call"].update(ask=None, bid=None, delta=None, strike=None)
    p["age_s"] = None
    p = json.loads(json.dumps(p, allow_nan=True).replace("NaN", "null"))      # as the reader serves it
    out = go(tmp_path, page_routes(p))
    box = plain(box_html(out["sp-boxes"]["h"], "O15"))
    assert "bar — · fired: unknown" in box and "rsi — · close —" in box
    assert "n — of 30 needed" not in box and "n —" in box
    assert "open — · closed — · wins — · P&L —" in box
    assert "counts, not findings" not in box.split("PUT side")[0], "an unknown closed count was called a count"
    now = plain(out["sp-now"]["h"])
    assert "Strategy-space orders today — of —" in now
    assert "TSLA261120C00440000 2026-11-20 — — — —" in now
    assert "0 s ago" not in out["sp-asof"]["t"] and "ago" not in out["sp-asof"]["t"]


def test_the_ranking_lost_its_rank_order(tmp_path):
    """The view's ranking list is in rank order for the eligible. The page numbers the eligible as
    served and does not re-sort them (a re-sort by score would put an option-tier side behind an
    underlying-tier one). A side that fires without being eligible is shown but has no rank."""
    p = strategies_payload()
    p["ranking"] = [
        {"strategy_id": "S-A", "side": "put", "status": "ELIGIBLE", "tier": "option", "n": 31,
         "score": 0.05, "fired_now": True},
        {"strategy_id": "S-B", "side": "call", "status": "ELIGIBLE", "tier": "underlying", "n": 400,
         "score": 0.9, "fired_now": True},
        {"strategy_id": "S-C", "side": "call", "status": "NEGATIVE", "tier": "underlying", "n": 90,
         "score": -0.2, "fired_now": True},
        {"strategy_id": "S-D", "side": "put", "status": "INSUFFICIENT", "tier": None, "n": 3,
         "score": None, "fired_now": False}]
    out = go(tmp_path, page_routes(p))
    rows = re.findall(r"<tr>(.*?)</tr>", out["sp-rank"]["h"])
    cells = [[plain(c) for c in re.findall(r"<td>(.*?)</td>", r)] for r in rows[:3]]
    assert [c[:3] for c in cells] == [["1", "S-A", "PUT"], ["2", "S-B", "CALL"], ["—", "S-C", "CALL"]]
    assert [c[3:] for c in cells] == [
        ["ELIGIBLE", "option", "31", "0.050", "firing now"],
        ["ELIGIBLE", "underlying", "400", "0.900", "firing now"],
        ["NEGATIVE", "underlying", "90", "-0.200", "firing now"]]
    assert "1 other side is neither eligible nor firing now; it is in its box." in plain(rows[3])
    p["ranking"] = []
    empty = plain(go(tmp_path, page_routes(p))["sp-rank"]["h"])
    assert "No side is eligible or firing" in empty and "30 or more trades" in empty


GATE_SENTENCE = "Early on this is the expected answer"


def test_the_ranking_blamed_the_gate_for_a_cycle_that_read_nothing(tmp_path):
    """An empty ranking table has two very different causes. Either the cycle READ and the gate
    refused every side (the expected answer early on), or the cycle read NOTHING (the feed is down,
    the switch is off, a prod profile, no bar book, outside the session) and the writer wrote an
    empty ranking beside a note, even while the evidence file held an ELIGIBLE side. The page gave
    the first answer for both, so an outage read as the gate working: 'the gate refuses a side
    until it has 30 or more trades' under a view that evaluated no side at all."""
    for note in ("no usable Webull one-minute series (the feed is down)",
                 "money gate: prod: this is a paper-only lab strategy and the venue is real money",
                 "switched off in configuration (strategy_space_enabled)",
                 "the Webull bar book is 'off', not 'on' (TBOT_WEBULL_BARS=on): the strategy space "
                 "has no bars it may read",
                 "outside the regular session"):
        p = strategies_payload()
        p.update(note=note, ranking=[])
        out = go(tmp_path, page_routes(p))["sp-rank"]
        text = plain(out["h"])
        assert f"Nothing was evaluated this cycle: {note}." in text, text
        assert "The list is empty for that reason; the gate did not refuse every side." in text
        assert GATE_SENTENCE not in text and "30 or more trades" not in text, note
        assert "No side is eligible" not in text
        assert len(re.findall(r"<tr>", out["h"])) == 1
    # the writer's own full stop is not doubled
    p = strategies_payload()
    p.update(note="the feed is down.", ranking=[])
    assert "Nothing was evaluated this cycle: the feed is down. The list is empty" in \
        plain(go(tmp_path, page_routes(p))["sp-rank"]["h"])
    # a view that says its switch is off, with no note: the switch is the reason
    p = strategies_payload()
    p.update(enabled=False, note=None, ranking=[])
    off = plain(go(tmp_path, page_routes(p))["sp-rank"]["h"])
    assert "Nothing was evaluated this cycle: the strategy space switch is OFF." in off
    assert GATE_SENTENCE not in off
    # the sides ARE listed but the cycle reported a problem: nothing is claimed about the gate
    p = strategies_payload()
    p["ranking"] = [r for r in p["ranking"] if r["status"] != "ELIGIBLE"]
    p["note"] = "ValueError: the day's fire log could not be read"
    partial = plain(go(tmp_path, page_routes(p))["sp-rank"]["h"])
    assert ("No side is shown as eligible or firing, but this cycle did not complete a normal read: "
            "ValueError: the day's fire log could not be read. Do not read this as the gate's "
            "verdict.") in partial
    assert "Nothing was evaluated" not in partial and GATE_SENTENCE not in partial
    assert "34 other sides are neither eligible nor firing now; each is in its box." in partial
    # a cycle that READ, with the sides listed and none eligible: the gate sentence stands
    p = strategies_payload()
    p["ranking"] = [r for r in p["ranking"] if r["status"] != "ELIGIBLE"]
    healthy = plain(go(tmp_path, page_routes(p))["sp-rank"]["h"])
    assert "No side is eligible or firing. " + GATE_SENTENCE in healthy
    assert "30 or more trades and a bound above zero" in healthy
    assert "Nothing was evaluated" not in healthy and "did not complete" not in healthy


def test_the_ranking_listed_every_side(tmp_path):
    """The writer lists all 36 sides, best first. The ranking table is the sides that matter now,
    not a wall of 34 INSUFFICIENT rows, and it says how many it left out and where they are."""
    out = go(tmp_path, page_routes())
    rows = re.findall(r"<tr>(.*?)</tr>", out["sp-rank"]["h"])
    assert len(rows) == 3, len(rows)
    first = plain(rows[0])
    assert first.startswith("1 S-RSI30M5 O15: Market RSI mean reversion CALL ELIGIBLE underlying 44 0.310")
    assert "O01, O06, O08, O09, O11, O12, O18: Market SMA crossover" in plain(rows[1])
    assert "34 other sides are neither eligible nor firing now; each is in its box." in plain(rows[2])


def test_a_status_was_only_a_colour(tmp_path):
    """Every status is a word in the text (ELIGIBLE, INSUFFICIENT, NEGATIVE), in the ranking and in
    the boxes, so the tab survives a greyscale screen and a screen reader."""
    p = strategies_payload()
    o01 = next(b for b in p["boxes"] if b["id"] == "O01")
    # a NEGATIVE verdict has its sample (the gate issues none below the floor of 30)
    o01["sides"]["put"]["evidence"].update(status="NEGATIVE", n=60)
    out = go(tmp_path, page_routes(p))
    spans = re.findall(r'<span class="spst (sp-[a-z]+)">([^<]*)</span>', out["sp-boxes"]["h"]
                       + out["sp-rank"]["h"])
    seen = {(cls, word) for cls, word in spans}
    assert ("sp-ok", "ELIGIBLE") in seen and ("sp-low", "INSUFFICIENT") in seen
    assert ("sp-neg", "NEGATIVE") in seen
    assert all(word for _cls, word in spans)


def test_a_live_reading_showed_no_age(tmp_path):
    """Every live value shows its age (docs/strategy-space.md section 8). A reading's bar closed
    some time before the view was written, and the view itself has an age: the page adds the two,
    on the server's own stamps (never the viewer's clock). An age it cannot state is left out,
    not printed as zero."""
    as_of = IN_SESSION - dt.timedelta(seconds=20)
    p = strategies_payload(as_of=as_of.isoformat(), age_s=20.0)
    o15 = next(b for b in p["boxes"] if b["id"] == "O15")["sides"]["call"]["reading"]
    o15["bar_end"] = (as_of - dt.timedelta(minutes=5)).isoformat()
    o01 = next(b for b in p["boxes"] if b["id"] == "O01")["sides"]
    o01["call"]["reading"]["bar_end"] = (as_of - dt.timedelta(hours=18)).isoformat()
    o01["put"]["reading"]["bar_end"] = "not a time"
    boxes = go(tmp_path, page_routes(p))["sp-boxes"]["h"]
    assert "bar 11-03 10:54 ET (5 min old) · FIRED" in plain(box_html(boxes, "O15"))
    o01_text = plain(box_html(boxes, "O01"))
    assert "(18 h old) · not fired" in o01_text, o01_text
    assert "bar — · not fired" in o01_text, "an unreadable time was given an age"
    # the view's own age is unknown (a view dated in the future): no age is claimed at all
    p["age_s"] = None
    unknown = plain(box_html(go(tmp_path, page_routes(p))["sp-boxes"]["h"], "O15"))
    assert "old)" not in unknown and "bar 11-03" in unknown
    # (the prices in the "now" block carry their own stamps: test_a_possible_buy_claimed_the_views_own_time)


def test_a_possible_buy_claimed_the_views_own_time(tmp_path):
    """The writer stamps each direction with the time it was priced (``priced_at``), and a stamp can
    be older than the view: a pricing step that fails leaves the last cycle's contract in place.
    'Quotes as of <the view's time>' said the contract was as fresh as the view. Each row now says
    when it was priced, with its age (the view's own age plus the gap to the view's time); a stamp
    the page cannot read is a dash, never the view's time; and no sentence says the prices are as
    of the view."""
    as_of = IN_SESSION - dt.timedelta(seconds=20)
    p = strategies_payload(as_of=as_of.isoformat(), age_s=20.0)
    p["possible_buys"]["call"]["priced_at"] = as_of.isoformat()                 # priced this cycle
    p["possible_buys"]["put"] = {"none": "no contract passed the cost gate",
                                 "priced_at": (as_of - dt.timedelta(minutes=3)).isoformat()}   # last time

    def rows(payload: dict) -> list[str]:
        html_ = go(tmp_path, page_routes(payload))["sp-now"]["h"]
        return [plain(r) for r in re.findall(r"<tr>(.*?)</tr>", html_)]

    header, call, put = rows(p)
    assert header.endswith("Limit Friction Priced")
    assert call.endswith("$9.85 $0.20 10:59:40 ET (20 s old)"), call
    assert put.endswith("PUT none: no contract passed the cost gate 10:56:40 ET (3 min old)"), put
    now_text = plain(go(tmp_path, page_routes(p))["sp-now"]["h"])
    assert "Quotes as of" not in now_text and "when each direction was priced" in now_text
    # a stamp that is missing or cannot be read is a dash, not the view's time
    for bad in (None, "not a time", 12345, ""):
        p["possible_buys"]["call"]["priced_at"] = bad
        assert rows(p)[1].endswith("$9.85 $0.20 —"), bad
    del p["possible_buys"]["call"]["priced_at"]
    assert rows(p)[1].endswith("$9.85 $0.20 —")
    assert rows({**p, "possible_buys": {}})[1].endswith("CALL no reading —")
    # the view's own age is unknown (a view dated in the future): the stamp stays, no age is claimed
    p["possible_buys"]["call"]["priced_at"] = as_of.isoformat()
    p["age_s"] = None
    unknown = rows(p)
    assert unknown[1].endswith("$9.85 $0.20 10:59:40 ET") and "old)" not in unknown[1] + unknown[2]


def test_a_box_did_not_say_where_it_ranked(tmp_path):
    """Each side of an adapted or same-as box says where it stands in the ranking the page shows
    above (its place and the size of the list), or that it is not in it. A same-as box ranks as its
    parent's signal does."""
    boxes = go(tmp_path, page_routes())["sp-boxes"]["h"]
    o15 = plain(box_html(boxes, "O15"))
    call, put = o15.split("PUT side")
    assert "rank 1 of 2" in call and "not ranked" in put
    o06 = plain(box_html(boxes, "O06"))                       # same as S-SMA2050D, whose PUT is rank 2
    assert "not ranked" in o06.split("PUT side")[0] and "rank 2 of 2" in o06.split("PUT side")[1]
    p = strategies_payload()
    p["ranking"] = []
    empty = plain(box_html(go(tmp_path, page_routes(p))["sp-boxes"]["h"], "O15"))
    assert "rank 1 of" not in empty and empty.count("not ranked") == 2


def test_the_last_pick_was_printed_as_a_dump(tmp_path):
    """The selector's last pick carries a dozen fields (the signal key, the bar, the score). The
    page prints who, which contract, at what limit, how many and when, in one line."""
    p = strategies_payload()
    p["selector"]["last_pick"] = {
        "strategy_id": "S-RSI30M5", "side": "call", "bar_end": "2026-11-03T10:30:00-05:00",
        "tier": "underlying", "n": 44, "score": 0.31,
        "signal_key": "S-RSI30M5|call|2026-11-03T10:30:00-05:00", "occ": "TSLA261120C00440000",
        "limit": 9.85, "quantity": 1, "at": "2026-11-03T10:31:05-05:00"}
    now = plain(go(tmp_path, page_routes(p))["sp-now"]["h"])
    assert "Last pick S-RSI30M5 CALL, TSLA261120C00440000, limit $9.85, qty 1, at 11-03 10:31 ET" in now
    assert "signal_key" not in now and "Why there was none" not in now


def test_a_pick_from_an_earlier_day_read_as_todays(tmp_path):
    """The writer keeps its last pick for the life of the process and never clears it, so on the
    next session (a bot that was not restarted) the line is yesterday's pick. A bare clock time
    ('at 10:31:05 ET') reads as today's. The pick carries its date, in Eastern time."""
    p = strategies_payload()
    p["selector"]["last_pick"] = {"strategy_id": "S-RSI30M5", "side": "put",
                                  "occ": "TSLA261120P00430000", "limit": 8.4, "quantity": 1,
                                  "at": "2026-11-02T20:45:10+00:00"}
    now = plain(go(tmp_path, page_routes(p))["sp-now"]["h"])
    assert "Last pick S-RSI30M5 PUT, TSLA261120P00430000, limit $8.40, qty 1, at 11-02 15:45 ET" in now
    assert "at 15:45:10" not in now


def test_the_last_shadow_trade_was_printed_as_a_dump(tmp_path):
    boxes = go(tmp_path, page_routes())["sp-boxes"]["h"]
    o15 = plain(box_html(boxes, "O15"))
    assert "last TSLA261120C00440000 TAKE_PROFIT $4.20" in o15
    assert "entry_at" not in o15 and "would_be_blocked_by" not in o15


def test_the_cycle_note_and_the_inputs_were_dropped(tmp_path):
    """The writer says, in the view, why a cycle read nothing (a note), which settings it had to
    correct, and what it read (the one-minute bars and the daily history, and whether they were
    stale or unusable). A page that drops them leaves the operator to guess why every box is refused."""
    p = strategies_payload()
    p.update(note="no usable Webull one-minute series (the feed is behind)",
             settings_notes=["strategy_space_bound_z 9 is above its ceiling of 4.0; using 4.0"])
    p["inputs"]["minutes"].update(stale="the newest closed one-minute bar ended 240s ago (limit 180s)",
                                  history_error="history file unreadable")
    p["inputs"]["daily"] = {"ok": False, "reason": "no dated daily source is wired", "sessions": 0}
    head = go(tmp_path, page_routes(p))["sp-head"]["h"]
    text = plain(head)
    assert "Cycle note no usable Webull one-minute series (the feed is behind)" in text
    assert "Settings note strategy_space_bound_z 9 is above its ceiling of 4.0; using 4.0" in text
    assert ("One-minute bars 120 live, 3,900 with history".replace("3,900", "3900") in text
            and "from webull" in text)
    assert "STALE: the newest closed one-minute bar ended 240s ago (limit 180s). History: history file unreadable." in text
    assert "Daily bars NOT USABLE, 0 completed sessions. no dated daily source is wired." in text
    assert head.count('class="warn"') == 4
    quiet = plain(go(tmp_path, page_routes())["sp-head"]["h"])
    assert "Cycle note" not in quiet and "Settings note" not in quiet
    assert "Daily bars ok, 260 completed sessions" in quiet and "STALE" not in quiet


def test_shadow_mode_was_drawn_as_if_it_could_order(tmp_path):
    """In ``shadow`` mode the strategy space evaluates and records and never orders; in ``act`` it
    may open one position at a time, through the full risk engine. The header says which, in
    words, and a switch that is off or a mode that is shadow is marked as a warning."""
    act = go(tmp_path, page_routes())["sp-head"]["h"]
    assert "Mode act: may open one position at a time, through the full risk engine" in plain(act)
    assert 'class="warn"' not in act
    shadow = go(tmp_path, page_routes({**strategies_payload(), "mode": "shadow"}))
    assert "Mode shadow: evaluates and records, never places an order" in plain(shadow["sp-head"]["h"])
    assert 'class="warn">shadow: evaluates' in shadow["sp-head"]["h"]
    assert "mode shadow" in shadow["t-sp"]["t"]
    off = go(tmp_path, page_routes({**strategies_payload(), "enabled": False}))
    assert "Switch (paper only) OFF" in plain(off["sp-head"]["h"]) and "switch OFF" in off["t-sp"]["t"]
    unknown = go(tmp_path, page_routes({**strategies_payload(), "enabled": None, "mode": None}))
    assert "Switch (paper only) unknown" in plain(unknown["sp-head"]["h"])
    assert "Mode unknown" in plain(unknown["sp-head"]["h"])


def test_a_source_line_the_catalogue_cited_was_dropped(tmp_path):
    boxes = go(tmp_path, page_routes())["sp-boxes"]["h"]
    text = plain(box_html(boxes, "O01"))
    assert ("source: https://example.test/quantjourney-bt/strategies/o01.py "
            "(54-55 synthetic features; 67-70 synthetic entry)") in text


def test_the_possible_buys_invented_a_contract(tmp_path):
    p = strategies_payload()
    p["possible_buys"] = {"call": {"none": "the cheapest call costs $1,640 against a $1,500 cap"},
                          "put": {}}
    now = plain(go(tmp_path, page_routes(p))["sp-now"]["h"])
    assert "CALL none: the cheapest call costs $1,640 against a $1,500 cap" in now
    assert "PUT none: no contract named" in now
    p["possible_buys"] = {}
    now = plain(go(tmp_path, page_routes(p))["sp-now"]["h"])
    assert "CALL no reading" in now and "PUT no reading" in now
    full = plain(go(tmp_path, page_routes())["sp-now"]["h"])
    assert "Delta Limit Friction" in full
    assert "CALL TSLA261120C00440000 2026-11-20 440.00 $9.80 $9.60 0.52 $9.85 $0.20" in full


def test_a_same_as_box_showed_no_sides(tmp_path):
    """A SAME AS box repeats its parent's signal. When the file does not repeat the parent's sides
    inside the box (the design's "show the parent's sides"), the page reads them from the adapted
    box with that strategy id and says so; a box that carries its own keeps its own."""
    p = strategies_payload()
    o06 = next(b for b in p["boxes"] if b["id"] == "O06")
    o06["sides"] = {}
    o11 = next(b for b in p["boxes"] if b["id"] == "O11")
    o11["sides"]["call"]["reading"]["note"] = "O11's own reading"
    boxes = go(tmp_path, page_routes(p))["sp-boxes"]["h"]
    shown = plain(box_html(boxes, "O06"))
    assert "SAME AS S-SMA2050D" in shown and "sides shown from the adapted box O01" in shown
    assert "CALL side" in shown and "PUT side" in shown and "evidence" in shown
    own = plain(box_html(boxes, "O11"))
    assert "O11's own reading" in own and "sides shown from" not in own
    orphan = next(b for b in p["boxes"] if b["id"] == "O12")
    orphan.update(sides={}, strategy_id="S-NOBODY")
    text = plain(box_html(go(tmp_path, page_routes(p))["sp-boxes"]["h"], "O12"))
    assert "no data for this side" in text and "sides shown from" not in text


def test_a_not_applicable_box_drew_sides(tmp_path):
    """Only the adapted and same-as boxes have a reading, evidence and shadow results. The other
    two groups show the id, title, source, logic, bars, instrument, decision and reason, and
    nothing that looks like a live reading."""
    boxes = go(tmp_path, page_routes())["sp-boxes"]["h"]
    for box_id, tag in (("O14", "NOT APPLICABLE"), ("WF01", "METHOD")):
        text = plain(box_html(boxes, box_id))
        assert tag in text and f"synthetic reason for {box_id}" in text
        assert "source: https://example.test/quantjourney-bt/strategies/" in text
        assert "bars:" in text and "instrument:" in text
        assert "reading" not in text and "evidence" not in text and "shadow" not in text
        assert "CALL side" not in text and "PUT side" not in text and "no data for this side" not in text


# ---------------------------------------------------------------------------- the bot's own four
def test_the_bot_boxes_invented_a_status_the_endpoints_did_not_serve(tmp_path):
    """The four bot boxes are drawn from the reads the page already makes. Each shows what that
    read holds and links to its own tab; a field the read does not hold is not guessed."""
    drive = {"available": True, "stale": False, "market_closed": False, "fires": True,
             "direction": "up", "move": 0.0123, "in_window": True,
             "why": "the move is 1.23% off the official open"}
    mr = {"available": True, "stale": False, "state": {"enabled": False, "fires_today": 2,
          "fires_cap": 10, "open_position": "TSLA261120C00440000",
          "last": {"status": "no-signal", "side": None}}}
    lt = {"available": True, "enabled": True, "n_open": 1, "n_closed_trades": 7,
          "label": "INSUFFICIENT: 7 of 30 closed trades. These are counts, not findings."}
    sg = {"available": True, "desk": {"line": "signal desk: conviction: up 0.31 (<0.40)",
                                      "at": "2026-11-03T10:59:00-05:00", "age_s": 60.0}}
    routes = page_routes(**{"/api/opening_drive": drive, "/api/macd_rsi": mr,
                            "/api/long_term": lt, "/api/signals": sg})
    boxes = go(tmp_path, routes)["sp-boxes"]["h"]
    lines = {bid: plain(box_html(boxes, bid)) for bid, *_ in SS_BOTS}
    assert "fires up +1.23%. the move is 1.23% off the official open" in lines["BOT-DRIVE"]
    assert "switch OFF · entries today 2 of 10 · open position: TSLA261120C00440000 · last bar read: no-signal" \
        in lines["BOT-MACDRSI"]
    assert "switch ON · 1 open · 7 closed trades. INSUFFICIENT: 7 of 30 closed trades." in lines["BOT-LONGTERM"]
    assert "last report 10:59:00 ET (1 min ago): signal desk: conviction: up 0.31 (<0.40)" in lines["BOT-DESK"]
    # an absent field is a dash, an absent block is not made up, an unanswered read is said so
    mr["state"] = {"enabled": True}
    lt_gone = None
    routes = page_routes(**{"/api/opening_drive": {**drive, "stale": True, "stale_why": "behind"},
                            "/api/macd_rsi": mr, "/api/long_term": lt_gone})
    del routes["/api/signals"]
    lines = {bid: plain(box_html(go(tmp_path, routes)["sp-boxes"]["h"], bid)) for bid, *_ in SS_BOTS}
    assert "STALE. behind" in lines["BOT-DRIVE"]
    assert "switch ON · entries today — of — · open position: none" in lines["BOT-MACDRSI"]
    assert "last bar read" not in lines["BOT-MACDRSI"]
    assert "/api/long_term did not answer" in lines["BOT-LONGTERM"]
    assert "/api/signals did not answer" in lines["BOT-DESK"]
    # a switch the read does not state is unknown, not OFF
    routes = page_routes(**{"/api/long_term": {"available": True}})
    unknown = plain(box_html(go(tmp_path, routes)["sp-boxes"]["h"], "BOT-LONGTERM"))
    assert "switch unknown · — open · — closed trades" in unknown


def test_a_bot_box_linked_to_a_valid_tab_that_differs_from_its_own(tmp_path):
    """The view may name a tab for a bot box, and it is honored when it is one of this page's
    tabs and not "shadow" (the tab the strategy_space grid itself is drawn on, since UI-8 step 1
    folded the Strategies tab into Shadow/Learning -- a box cannot link to its own hosting tab).
    BOT-DESK's own fallback is "shadow" (its real reading, /api/signals, lives there); naming
    "paper" instead is honored over that fallback."""
    p = strategies_payload()
    next(b for b in p["boxes"] if b["id"] == "BOT-DESK")["tab"] = "paper"
    boxes = go(tmp_path, page_routes(p))["sp-boxes"]["h"]
    assert NAV_LINK.findall(box_html(boxes, "BOT-DESK")) == [("paper", "paper")]


def test_a_bot_box_linked_to_something_that_is_not_a_tab(tmp_path):
    """Anything that is not one of this page's two tabs, or is "shadow" itself, falls back to
    the tab that shows that strategy ("paper" for BOT-DRIVE, the real strategy's own panel)."""
    cases = {"shadow": "paper", "nonsense": "paper", "": "paper",
             "../api/halt": "paper", EVIL: "paper", None: "paper", 7: "paper"}
    for given, expected in cases.items():
        p = strategies_payload()
        next(b for b in p["boxes"] if b["id"] == "BOT-DRIVE")["tab"] = given
        boxes = go(tmp_path, page_routes(p))["sp-boxes"]["h"]
        assert NAV_LINK.findall(box_html(boxes, "BOT-DRIVE")) == [(expected, expected)], given


def test_a_bot_box_the_page_did_not_know_was_given_a_status(tmp_path):
    """A bot box whose id the page has no read for is drawn with its own title and logic and says,
    in words, that no live reading is wired to it. It does not borrow another strategy's status,
    and it links to a tab that exists."""
    p = strategies_payload()
    p["boxes"].append({"id": "BOT-NEW", "kind": "bot", "title": "A new strategy", "logic": "Does a thing.",
                       "tab": "paper"})
    out = go(tmp_path, page_routes(p))
    boxes = out["sp-boxes"]["h"]
    new = box_html(boxes, "BOT-NEW")
    text = plain(new)
    assert "A new strategy" in text and "Does a thing." in text
    assert "No live reading is wired to this box." in text
    assert NAV_LINK.findall(new) == [("paper", "paper")]
    assert "Bot's own (5 of 4)" in plain(boxes), "the group did not say it holds more than the design"
    assert "5 of 4" not in plain(box_html(boxes, "BOT-DRIVE"))


# ---------------------------------------------------------------------------- the markup agrees
def test_a_tab_was_listed_in_three_places_and_missing_from_the_fourth():
    """A tab exists in four places in index.html: the navigation, the CSS rule that shows its
    pane, the ``TABS`` list the hash is checked against, and the pane itself. "shadow" (which
    hosts the strategy_space grid as a collapsed drill-down since UI-8 step 1, 2026-11-05 --
    there is no "Strategies" tab of its own any more) is in all four, in one order, and every id
    the grid writes sits inside that one pane exactly once."""
    page = INDEX.read_text(encoding="utf-8")
    nav = re.search(r'<nav class="tabs".*?</nav>', page, re.S).group(0)
    nav_tabs = re.findall(r'<a class="tab" data-tab="([\w-]+)" href="#\1">', nav)
    code = script_code()
    listed = json.loads(re.search(r"const TABS=(\[[^\]]*\]);", code).group(1))
    css = re.search(r"<style>(.*?)</style>", page, re.S).group(1)
    shown = re.findall(r'body\[data-tab="([\w-]+)"\] #pane-([\w-]+)', css)
    panes = re.findall(r'<div class="pane" id="pane-([\w-]+)" data-pane="([\w-]+)"', page)
    assert nav_tabs == listed == list(TABS), (nav_tabs, listed)     # the navigation and TABS: one order
    assert "shadow" in listed
    assert sorted(t for t, _p in shown) == sorted(listed), shown      # the CSS rule: the same tabs
    assert all(t == p for t, p in shown) and all(i == d for i, d in panes)
    assert sorted(i for i, _d in panes) == sorted(listed)             # and one pane for each
    pane = page[page.index('<div class="pane" id="pane-shadow"'):page.index("</main>")]
    pane_ids = re.findall(r'\bid="([^"]+)"', pane)
    written = set(re.findall(r'\$\(\s*"((?:sp-|t-sp)[A-Za-z0-9_-]*)"\s*\)', code))
    assert written == set(SP_IDS), written
    for name in SP_IDS:
        assert pane_ids.count(name) == 1, name
        assert page.count(f'id="{name}"') == 1, name


def test_a_local_name_in_the_strategies_block_shadowed_a_page_function():
    """``const want=spNum(exp[g])`` inside ``renderSpBoxes`` hid the page's own ``want(tab)``, the
    function every lazy tab draw is gated on, and ``const n=...`` inside ``spEvidenceHtml`` hid the
    number formatter ``n()``. Neither changed a result, but a later call to ``want(...)`` or
    ``n(...)`` in that block would have called a number. No name declared in the Strategies block
    is also declared at the top level of the rest of the script."""
    code = script_code()
    start, end = code.index("const SP_FLOOR"), code.index("const READ_TIMEOUT_MS")
    block, outside = code[start:end], code[:start] + code[end:]
    page_names = (set(re.findall(r"^function (\w+)\(", outside, re.M))
                  | set(re.findall(r"^(?:const|let|var) (\w+)\s*=", outside, re.M)))
    assert {"want", "n", "money", "esc"} <= page_names, "premise: the page-level names were found"
    declared = set(re.findall(r"\b(?:const|let|var)\s+(\w+)", block))
    assert not declared & page_names, sorted(declared & page_names)


def test_the_strategies_tab_made_a_request_of_its_own():
    """The tab's whole network cost is one literal GET in refresh(), kept on ``D`` beside the
    others and drawn through ``dr`` (closed tabs are not drawn)."""
    code = script_code()
    refresh = code.split("async function refresh(")[1].split("function paint(")[0]
    assert refresh.count('get("/api/shadow_learning/strategies")') == 1
    assert 'D.sp=await get("/api/shadow_learning/strategies");' in refresh
    block = code[code.index("const SP_FLOOR"):code.index("const READ_TIMEOUT_MS")]
    assert "get(" not in block and "fetch(" not in block
    paint = code.split("function paint(")[1]
    for call in ('dr("shadow","sp-head",()=>renderSpHead(D.sp));',
                 'dr("shadow","sp-now",()=>renderSpNow(D.sp));',
                 'dr("shadow","sp-rank",()=>renderSpRank(D.sp),"row");',
                 'dr("shadow","sp-boxes",()=>renderSpBoxes(D));'):
        assert call in paint, call


# ---------------------------------------------------------------------------- a real browser
@pytest.fixture(scope="module")
def browser():
    """Chromium, when this machine has it; the node tests above carry the rest when it does not."""
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844), (320, 700)])
def test_a_long_unbroken_value_pushed_the_strategies_tab_sideways(browser, width, height):
    """A source URL, a contract symbol, a strategy id or a reading's note is a long word with no
    place to break. In a grid of boxes that means a page that scrolls sideways on a phone. Every box
    wraps its own text, the tables scroll inside their own panel, and the page does not move."""
    from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs

    word = "x" * 240
    p = strategies_payload()
    for b in p["boxes"]:
        b["title"] = word
        if b["kind"] == "gallery":
            b["source_url"] = "https://example.test/" + word
            b["reason"] = word
            for side in b["sides"].values():
                side["reading"].update(note=word, refused=word, values={word: 1.0})
                side["evidence"]["note"] = word
    p["possible_buys"]["call"]["occ"] = "TSLA" + word
    p["ranking"][0]["strategy_id"] = word
    p["selector"]["last_no_pick"] = word
    p["evidence"]["note"] = word
    page, errors, _ = open_page(browser, width, height, routes_for_the_tabs(**{"/api/strategies": p}),
                                tab="shadow")
    # UI-8 step 1 (2026-11-05): the grid sits inside a <details> collapsed by default; open it
    # so its boxes are actually laid out (a collapsed panel's children have no box dimensions).
    page.evaluate("() => { document.getElementById('sp-detail').open = true; }")
    m = page.evaluate("""() => ({sw: document.documentElement.scrollWidth,
        cw: document.documentElement.clientWidth,
        boxes: document.querySelectorAll('[data-box]').length,
        wide: [...document.querySelectorAll('.spbox')].filter(b => b.scrollWidth > b.clientWidth + 1)
              .map(b => b.dataset.box)})""")
    page.close()
    assert m["boxes"] == 54, m["boxes"]
    assert m["sw"] == m["cw"], f"the Shadow/Learning tab scrolls sideways at {width}: {m}"
    assert m["wide"] == [], f"these boxes overflow themselves at {width}: {m['wide'][:5]}"
    assert not errors, errors


def test_the_strategies_tab_was_blank_or_hidden_in_a_real_browser(browser):
    """The same page, the answered state, in Chromium: every id the grid writes is visible and
    non-blank once its <details> is open, the 54 boxes are on the page, the bot's own four link
    to tabs, and a stale view is dimmed and says STALE where a reader looks first."""
    from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs

    page, errors, requests = open_page(browser, tab="shadow")
    try:
        # UI-8 step 1 (2026-11-05): the grid is a collapsed-by-default <details> drill-down;
        # open it so the visibility checks below see its real state, not "collapsed".
        page.evaluate("() => { document.getElementById('sp-detail').open = true; }")
        m = page.evaluate("""(ids) => ({
            shown: [...document.querySelectorAll('.pane')]
                   .filter(p => getComputedStyle(p).display !== 'none').map(p => p.dataset.pane),
            ids: Object.fromEntries(ids.map(i => { const e = document.getElementById(i);
                 return [i, e ? [e.offsetParent !== null, (e.innerText || '').trim().length] : null]; })),
            boxes: document.querySelectorAll('[data-box]').length,
            links: [...document.querySelectorAll('#sp-boxes a')]
                   .map(a => [a.dataset.tab, a.getAttribute('href')])})""", SP_IDS)
        assert m["shown"] == ["shadow"]
        for name, (visible, length) in m["ids"].items():
            assert visible and length > 0, f"#{name} is not visible or is blank"
        assert m["boxes"] == 54
        assert m["links"] == [["paper", "#paper"], ["paper", "#paper"], ["paper", "#paper"],
                              ["shadow", "#shadow"]]
        # following a bot box's link opens that tab and asks for nothing
        before = len(requests)
        page.click('#sp-boxes a[data-tab="paper"]')
        page.wait_for_timeout(150)
        shown = page.evaluate("() => [...document.querySelectorAll('.pane')]"
                              ".filter(p => getComputedStyle(p).display !== 'none').map(p => p.dataset.pane)")
        assert shown == ["paper"] and requests[before:] == []
    finally:
        page.close()
    assert not errors, errors
    stale = strategies_payload(stale=True, stale_why="the view is 900 s old", age_s=900.0)
    page, errors, _ = open_page(browser, routes=routes_for_the_tabs(**{"/api/strategies": stale}),
                                tab="shadow")
    try:
        page.evaluate("() => { document.getElementById('sp-detail').open = true; }")
        caption = page.inner_text("#sp-asof")
        opacity = page.evaluate("() => getComputedStyle(document.getElementById('sp-boxes')).opacity")
    finally:
        page.close()
    assert caption.startswith("STALE. As of ") and float(opacity) < 1.0, (caption, opacity)
    assert not errors, errors
