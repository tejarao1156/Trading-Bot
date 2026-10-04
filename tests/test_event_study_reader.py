"""The historical event study had a writer and no reader (EV-2).

``scripts/historical_event_study.py`` writes ``~/.trading-bot/event_study.json``. This is
the reader: ``GET /api/event_study``, a panel in the Learning tab, and the Feature-status
row, which is now read off the file instead of typed. The reader draws only numbers the
file holds, with the file's own "as of" and every reason it is not current; it
recommends nothing and has no control. A cell the study called INSUFFICIENT stays
INSUFFICIENT.

Every test is named after the way it goes wrong and was proven by reinstating that
mistake and watching the test fail. The documents come from the real writer run over a
small synthetic tape (so a field the writer adds is a field these tests see), never from
the operator's own file or the network.
"""
from __future__ import annotations

import ast
import copy
import datetime as dt
import importlib.util
import json
import pathlib
import re

import pytest

from tbot.config import load_config
from tbot.research import event_calendar as cal
from tbot.research import event_study as es
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, create_app
from tests.page_harness import js, run_page
from tests.test_dashboard_render import INDEX, fetched_paths, script_code
from tests.test_event_synthetic_tape import at, make_event, make_tape, trading_days, write_cache
from tests.test_no_control_exists_anywhere_on_the_page import violations
from tests.test_the_new_page_against_the_old_api import _renderer_source

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parents[1]
WRITTEN = dt.datetime(2026, 10, 3, 12, 0, tzinfo=es.ET)          # Saturday noon: the market is shut
NOW = WRITTEN + dt.timedelta(hours=4)
DAYS = trading_days(dt.date(2021, 1, 4), dt.date(2023, 12, 29))


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "historical_event_study_for_the_reader", ROOT / "scripts" / "historical_event_study.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------------ the document
@pytest.fixture(scope="module")
def written(tmp_path_factory):
    """The study's real output over a synthetic tape: 34 CPI events, 34 earnings events
    after the close and one FOMC, so some cells clear the floor and some do not."""
    base = tmp_path_factory.mktemp("event_study_reader_world")
    events, jumps = [], {}
    for n, i in enumerate(range(60, 60 + 12 * 34, 12)):
        events.append(make_event("cpi", DAYS[i], "10:00"))
        jumps[at(DAYS[i], 10, 0)] = 40.0 if n % 2 else -40.0
    for n, i in enumerate(range(66, 66 + 12 * 34, 12)):
        events.append(make_event("earnings", DAYS[i], "16:05"))
        jumps[at(DAYS[i], 16, 5)] = 60.0 if n % 2 else -60.0
    events.append(make_event("fomc", DAYS[600], "14:00"))
    write_cache(base / "cache", make_tape(DAYS, jumps=jumps))
    out = base / "event_study.json"
    status = _load_script().main(["--cache-dir", str(base / "cache"), "--out", str(out)],
                                 now=WRITTEN, events=tuple(events))
    assert status == 0 and out.exists()
    return json.loads(out.read_text())


def make_doc(written, **over) -> dict:
    """A copy of the written document whose calendar fingerprint is the current one (the
    synthetic calendar the fixture ran on is not the module's), with changes applied."""
    doc = copy.deepcopy(written)
    doc["inputs"]["calendar"]["digest"] = cal.calendar_digest()
    doc.update(over)
    return doc


def put(tmp_path, body) -> pathlib.Path:
    path = tmp_path / "event_study.json"
    path.write_text(body if isinstance(body, str) else json.dumps(body))
    return path


def state_for(tmp_path) -> DashboardState:
    return DashboardState(config={"data_dir": str(tmp_path)})


def served(tmp_path, now=NOW) -> dict:
    return api_mod._event_study_payload(state_for(tmp_path), now)


def drawn(payload, tmp_path, what="__els['evstudy'].innerHTML") -> dict:
    return run_page(f"""
      renderEventStudy({js(payload)});
      __out={{html:{what}, asof:__els['evstudy-asof'].textContent,
              cls:__els['evstudy-asof'].className, tag:__els['t-evstudy'].textContent,
              note:__els['evstudy-note'].textContent}};
    """, tmp_path=tmp_path)


def feature_row(tmp_path) -> dict:
    body = TestClient(create_app(state_for(tmp_path))).get("/api/features").json()
    return next(r for r in body["features"] if r["name"] == "historical event study")


def cells(doc):
    """Every dict in the kinds that carries a label and an n."""
    stack = [doc["kinds"]]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if "label" in node and "n" in node:
                yield node
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)


# ------------------------------------------------------------------ not produced / unreadable
def test_a_missing_event_study_was_drawn_as_a_table_of_zeros(tmp_path):
    body = served(tmp_path)                                  # no file in the directory
    assert body["available"] is False and body["status"] == "not_produced"
    assert body["kinds"] is None
    out = drawn(body, tmp_path)
    assert "Not produced yet" in out["html"] and "<table" not in out["html"]
    assert "not a table of zeros" in out["asof"]
    assert out["tag"] == "not produced yet"


def test_an_event_study_read_that_failed_did_not_answer_as_none(tmp_path):
    out = drawn(None, tmp_path)
    assert "did not answer" in out["html"] and "nothing here is current" in out["html"]
    assert out["tag"] == "no reading" and "dead" in out["cls"]


HOSTILE = {
    "not-json": "{ this is not json",
    "empty": "",
    "a-list": json.dumps([1, 2, 3]),
    "binary": None,                                          # written as bytes below
    "very-deep": "[" * 200_000 + "]" * 200_000,
    "wrong-schema": json.dumps({"schema": 99}),
    "bool-schema": json.dumps({"schema": True}),
    "no-kinds": "SCHEMA",                                    # a good document with no kinds
    "kinds-a-list": "KINDSLIST",
    "a-kind-missing": "KINDMISSING",
    "no-floor": "NOFLOOR",
    "string-floor": "STRINGFLOOR",
    "no-family": "NOFAMILY",
    "another-tier": "TIER",
}


def hostile_body(name, written):
    doc = make_doc(written)
    if name == "no-kinds":
        del doc["kinds"]
    elif name == "kinds-a-list":
        doc["kinds"] = [1]
    elif name == "a-kind-missing":
        del doc["kinds"]["jobs"]
    elif name == "no-floor":
        del doc["parameters"]["sample_floor"]
    elif name == "string-floor":
        doc["parameters"]["sample_floor"] = "30"
    elif name == "no-family":
        doc["preregistered"] = {"tests": "nope"}
    elif name == "another-tier":
        doc["provenance"] = "modelled, OPRA prints, option prices included"
    else:
        return HOSTILE[name]
    return doc


@pytest.mark.parametrize("name", list(HOSTILE))
def test_an_unreadable_event_study_raised(tmp_path, written, name):
    """Every hostile file is an answer, never a 500: the page reads ``unreadable`` and says
    so in words. Run through the endpoint, where an exception is a status code."""
    path = tmp_path / "event_study.json"
    body = hostile_body(name, written)
    if name == "binary":
        path.write_bytes(b"\x00\xff\xfe\x80" * 64)
    else:
        put(tmp_path, body)
    # The builder itself never raises (the endpoint's own net is a second layer, not the first).
    direct = served(tmp_path)
    assert direct["available"] is False and direct["status"] == "unreadable", name
    client = TestClient(create_app(state_for(tmp_path)), raise_server_exceptions=False)
    r = client.get("/api/event_study")
    assert r.status_code == 200, f"{name} answered {r.status_code}"
    got = r.json()
    assert got["available"] is False and got["status"] == "unreadable", got.get("note")
    assert got["kinds"] is None and got["note"]
    out = drawn(got, tmp_path)
    assert "Could not be read" in out["html"] and "<table" not in out["html"]
    assert out["tag"] == "could not be read"
    # The registry row, which reads the same file, also stays an answer.
    assert feature_row(tmp_path)["state"] == "DOWN"


def test_an_unreadable_event_study_raised_when_the_path_was_a_directory(tmp_path):
    (tmp_path / "event_study.json").mkdir()
    client = TestClient(create_app(state_for(tmp_path)), raise_server_exceptions=False)
    r = client.get("/api/event_study")
    assert r.status_code == 200 and r.json()["status"] == "unreadable"
    assert feature_row(tmp_path)["state"] == "DOWN"


def test_a_payload_builder_that_raised_took_the_event_study_endpoint_down(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("the builder raised")

    monkeypatch.setattr(api_mod, "_event_study_payload", boom)
    client = TestClient(create_app(state_for(tmp_path)), raise_server_exceptions=False)
    r = client.get("/api/event_study")
    assert r.status_code == 200
    got = r.json()
    assert got["available"] is False and "could not be read" in got["note"]
    assert "RuntimeError" in got["note"]
    out = drawn(got, tmp_path)
    assert "could not be read" in out["html"].lower()


def test_a_not_a_number_in_the_event_study_took_the_endpoint_down(tmp_path, written):
    """``json.loads`` accepts NaN and Infinity; a response that carried one cannot be
    serialised. They become unknown (null), never zero, and the endpoint still answers."""
    doc = make_doc(written)
    text = json.dumps(doc).replace('"premium": ', '"premium": NaN, "x": ', 1)
    put(tmp_path, text)
    r = TestClient(create_app(state_for(tmp_path)), raise_server_exceptions=False) \
        .get("/api/event_study")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert all(chunk not in r.text for chunk in ("NaN", "Infinity"))
    payload = served(tmp_path)
    flat = json.dumps(payload, allow_nan=False)             # raises on any non-finite float
    assert flat


# ------------------------------------------------------------------ stale
def test_a_stale_event_study_looked_fresh(tmp_path, written):
    """The file is rewritten only when its inputs change, so its age alone is not
    staleness; it is stale when the calendar has changed since, when it has no time of
    writing, when that time is in the future, or when it is older than the ceiling."""
    cases = {}
    cases["fresh"] = make_doc(written)
    old = make_doc(written)
    old["as_of"] = (NOW - dt.timedelta(days=api_mod.EVENT_STUDY_MAX_AGE_DAYS + 1)).isoformat()
    cases["too old"] = old
    changed = make_doc(written)
    changed["inputs"]["calendar"]["digest"] = "0" * 64
    cases["calendar changed"] = changed
    no_time = make_doc(written)
    del no_time["as_of"]
    cases["no as_of"] = no_time
    future = make_doc(written)
    future["as_of"] = (NOW + dt.timedelta(days=2)).isoformat()
    cases["future as_of"] = future
    naive = make_doc(written)
    naive["as_of"] = "2026-10-03T12:00:00"
    cases["naive as_of"] = naive
    no_print = make_doc(written)
    del no_print["inputs"]["calendar"]["digest"]
    cases["no calendar fingerprint"] = no_print

    got = {}
    for name, doc in cases.items():
        put(tmp_path, doc)
        got[name] = served(tmp_path)
    assert got["fresh"]["stale"] is False and got["fresh"]["stale_reasons"] == []
    for name in set(cases) - {"fresh"}:
        assert got[name]["stale"] is True, f"{name}: a stale study was served as current"
        assert got[name]["stale_reasons"], name
    assert "calendar has changed" in got["calendar changed"]["stale_reasons"][0]
    # A young file written long ago is still current: age alone is not staleness.
    quiet = make_doc(written)
    quiet["as_of"] = (NOW - dt.timedelta(days=api_mod.EVENT_STUDY_MAX_AGE_DAYS - 1)).isoformat()
    put(tmp_path, quiet)
    assert served(tmp_path)["stale"] is False

    stale = drawn(got["calendar changed"], tmp_path)
    fresh = drawn(got["fresh"], tmp_path)
    assert "NOT CURRENT" in stale["asof"] and "warn" in stale["cls"]
    assert "NOT CURRENT" not in fresh["asof"] and "warn" not in fresh["cls"]
    assert "Study written" in fresh["asof"] and "ago" in fresh["asof"]
    assert "rewritten only when its inputs change" in fresh["asof"], \
        "the age was shown without the study's own cadence"
    assert f"age ceiling {api_mod.EVENT_STUDY_MAX_AGE_DAYS} days" in fresh["asof"]


def test_a_stale_event_study_read_live_in_the_feature_table(tmp_path, written):
    old = make_doc(written)
    old["as_of"] = (dt.datetime.now(dt.UTC)
                    - dt.timedelta(days=api_mod.EVENT_STUDY_MAX_AGE_DAYS + 5)).isoformat()
    put(tmp_path, old)
    row = feature_row(tmp_path)
    assert row["state"] == "DOWN" and row["evidence"].startswith("NOT CURRENT"), row
    new = make_doc(written)
    new["as_of"] = (dt.datetime.now(dt.UTC) - dt.timedelta(hours=3)).isoformat()
    put(tmp_path, new)
    row = feature_row(tmp_path)
    assert row["state"] == "LIVE" and "NOT CURRENT" not in row["evidence"], row


# ------------------------------------------------------------------ the feature row
def test_the_features_row_said_the_data_was_unobtainable(tmp_path, written, monkeypatch):
    """The row said the sample was "not obtainable free" (Yahoo's 85-day cap) while eight
    years of one-minute bars sat in the cache, then BUILDING while the study and its reader
    were built. It is DERIVED now: present and how old, or not produced yet. A typed row
    would fail here, because a typed row cannot change with the file."""
    typed = {name: (state, why) for name, state, _s, why in api_mod.FEATURES}
    state, why = typed["historical event study"]
    assert state == api_mod.DERIVED, f"the row is typed again: {state!r} {why!r}"
    stale_words = ("85 days", "not obtainable", "blocked on", "Yahoo", "PLANNED")
    states = {}
    states["absent"] = feature_row(tmp_path)
    put(tmp_path, "{ not json")
    states["unreadable"] = feature_row(tmp_path)
    put(tmp_path, make_doc(written, as_of=(dt.datetime.now(dt.UTC)
                                           - dt.timedelta(hours=3)).isoformat()))
    states["present"] = feature_row(tmp_path)
    for name, row in states.items():
        assert not any(w in row["evidence"] for w in stale_words), (name, row)
        assert row["state"] != "PLANNED", name
    assert states["absent"]["state"] == "BUILDING"
    assert "not produced yet" in states["absent"]["evidence"]
    assert states["unreadable"]["state"] == "DOWN"
    assert states["present"]["state"] == "LIVE"
    assert "event_study.json written" in states["present"]["evidence"]
    assert "3 h ago" in states["present"]["evidence"], "the row did not say how old the file is"
    assert "pre-registered family of 15" in states["present"]["evidence"]
    assert len({r["evidence"] for r in states.values()}) == 3, "the row does not depend on the file"
    # The row is listed as derived, so a client can tell a measurement from a claim.
    body = TestClient(create_app(state_for(tmp_path))).get("/api/features").json()
    assert "historical event study" in body["derived"]
    # Typing it again is caught: swap the registry's entry for a typed claim.
    swapped = [(n, "LIVE", "2026-10-03", "wired") if n == "historical event study"
               else (n, s, since, w) for n, s, since, w in api_mod.FEATURES]
    monkeypatch.setattr(api_mod, "FEATURES", swapped)
    again = {n: s for n, s, _since, _w in api_mod.FEATURES}["historical event study"]
    assert again != api_mod.DERIVED, "the check above cannot tell a typed row from a derived one"


# ------------------------------------------------------------------ INSUFFICIENT
def test_insufficient_was_rendered_as_a_finding(tmp_path, written):
    put(tmp_path, make_doc(written))
    body = served(tmp_path)
    insufficient = [c for c in cells(body) if c["label"] == "INSUFFICIENT"]
    assert insufficient, "the fixture has no INSUFFICIENT cell"
    out = drawn(body, tmp_path)
    assert out["html"].count("INSUFFICIENT") >= len(insufficient)
    # Drawn on its own, an INSUFFICIENT cell is its n and the floor and no number, and is
    # never labelled FINDING.
    cell = {"n": 7, "label": "INSUFFICIENT", "floor": 30, "premium": 9.99, "median": 123.45,
            "controls_median": 5.5, "interval90": [1.1, 2.2], "median_signed_bp": 77.7,
            "mean_signed_bp": -66.6, "preregistered": "cpi.P1"}
    row = run_page(f"__out=esCellRow('|r(15)|',{js(cell)},30,true);", tmp_path=tmp_path)
    text = " ".join(str(c) for c in row)
    assert "INSUFFICIENT" in text and "FINDING" not in text
    assert "n 7 is below the floor of 30" in text
    for number in ("9.99", "123.45", "5.50", "1.10", "2.20", "77.70", "66.60"):
        assert number not in text, f"an INSUFFICIENT cell showed {number}"


def test_a_finding_that_was_not_earned_was_passed_on(tmp_path, written):
    """A file edited or damaged into claiming a finding is not believed: a FINDING stands
    only with n at the floor, a Holm-adjusted p under alpha, the same sign in both halves,
    and a pre-registered test behind the cell."""
    doc = make_doc(written)
    floor, alpha = doc["parameters"]["sample_floor"], doc["parameters"]["alpha"]
    tests = {t["id"]: t for t in doc["preregistered"]["tests"]}
    # Start from a clean state in which cpi.P1 is a real FINDING.
    base = tests["cpi.P1"]
    assert base["label"] == "FINDING", "the fixture's cpi.P1 is not a finding to start from"
    put(tmp_path, doc)
    got = served(tmp_path)
    assert {t["id"]: t["label"] for t in got["preregistered"]["tests"]}["cpi.P1"] == "FINDING"
    horizon_15 = got["kinds"]["cpi"]["minute_level"]["horizons"]["15"]
    assert horizon_15["preregistered"] == "cpi.P1" and horizon_15["label"] == "FINDING"

    def label_after(mutate):
        edited = copy.deepcopy(doc)
        mutate({t["id"]: t for t in edited["preregistered"]["tests"]}["cpi.P1"], edited)
        put(tmp_path, edited)
        body = served(tmp_path)
        by_id = {t["id"]: t["label"] for t in body["preregistered"]["tests"]}
        return by_id["cpi.P1"], body["kinds"]["cpi"]["minute_level"]["horizons"]["15"]["label"]

    assert label_after(lambda t, d: t.update(adjusted_p=alpha)) == ("DESCRIPTION", "DESCRIPTION")
    assert label_after(lambda t, d: t.update(adjusted_p=None)) == ("DESCRIPTION", "DESCRIPTION")
    # The test's own n below the floor is INSUFFICIENT; the cell keeps its own n, so it is
    # only demoted to a description.
    assert label_after(lambda t, d: t.update(n=floor - 1)) == ("INSUFFICIENT", "DESCRIPTION")
    assert label_after(lambda t, d: t["halves"][1].update(sign=-1)) == ("DESCRIPTION", "DESCRIPTION")
    assert label_after(lambda t, d: t["halves"][0].update(n=1)) == ("DESCRIPTION", "DESCRIPTION")
    assert label_after(lambda t, d: t.update(halves=None)) == ("DESCRIPTION", "DESCRIPTION")
    assert label_after(lambda t, d: t.update(label="A GREAT FIND")) == ("UNLABELLED", "DESCRIPTION")
    # A FINDING on a cell with no pre-registered test behind it is demoted.
    def loose(t, d):
        d["kinds"]["cpi"]["minute_level"]["horizons"]["30"].update(label="FINDING")
    edited = copy.deepcopy(doc)
    loose(None, edited)
    put(tmp_path, edited)
    assert served(tmp_path)["kinds"]["cpi"]["minute_level"]["horizons"]["30"]["label"] \
        == "DESCRIPTION"


def test_an_insufficient_cell_carried_a_number_to_the_page(tmp_path, written):
    doc = make_doc(written)
    cell = doc["kinds"]["cpi"]["minute_level"]["horizons"]["5"]
    cell.update(label="INSUFFICIENT", n=3, premium=8.88, median=1.0, interval90=[1, 2])
    put(tmp_path, doc)
    got = served(tmp_path)["kinds"]["cpi"]["minute_level"]["horizons"]["5"]
    assert got["label"] == "INSUFFICIENT" and got["n"] == 3
    assert "premium" not in got and "median" not in got and "interval90" not in got
    assert got["floor"] == doc["parameters"]["sample_floor"]


def test_a_study_below_the_floor_drew_a_decay_curve_or_a_finding(tmp_path, written):
    put(tmp_path, make_doc(written))
    body = served(tmp_path)
    cpi_decay = body["kinds"]["cpi"]["minute_level"]["decay"]
    deliveries_decay = body["kinds"]["deliveries"]["minute_level"]["decay"]
    assert cpi_decay["label"] != "INSUFFICIENT" and cpi_decay["steps"]
    assert deliveries_decay["label"] == "INSUFFICIENT" and not deliveries_decay.get("steps")
    out = drawn(body, tmp_path)["html"]
    assert "Decay curve" in out and "is below the floor of" in out


# ------------------------------------------------------------------ what is drawn
def test_the_p_values_were_printed_as_zero_and_the_share_lost_its_sign(tmp_path, written):
    """The Markdown prints six raw p-values as 0.0000, and a share above 1 with no word
    for why. The panel draws the JSON's exponent form and calls the share signed."""
    doc = make_doc(written)
    test = {t["id"]: t for t in doc["preregistered"]["tests"]}["cpi.P1"]
    test.update(raw_p=1.52562e-07, adjusted_p=1.52562e-06)
    kind = doc["kinds"]["cpi"]
    fw = kind["facing_existing_window"]
    fw.update(excess_share_inside_window=1.2345, excess_share_interval90=[0.9, 1.4],
              excess_total_bp=12.5, excess_total_interval90=[3.0, 20.0])
    put(tmp_path, doc)
    html = drawn(served(tmp_path), tmp_path)["html"]
    assert "1.52562e-7" in html and "1.52562e-6" in html, "the exponent form was lost"
    assert "<td>0.0000</td>" not in html
    assert "signed share of the excess movement inside that window is 1.23" in html
    assert "signed:" in html or "Basis: signed" in html, "the study's own basis sentence is missing"


def test_every_event_study_table_lost_its_provenance_line(tmp_path, written):
    put(tmp_path, make_doc(written))
    body = served(tmp_path)
    html = drawn(body, tmp_path)["html"]
    line = f"Provenance: {es.PROVENANCE}."
    assert html.count("<table") >= 20
    assert html.count(line) >= html.count("<table"), "a table was drawn without its provenance"
    for chunk in html.split("<table")[:-1]:
        assert line in chunk[-700:], "a table's provenance line is not directly above it"
    assert body["provenance"] == es.PROVENANCE
    assert "option price" in html and "Nasdaq prints only" in html


def test_the_event_study_panel_drew_a_number_the_file_does_not_hold(tmp_path, written):
    """Every number on the panel is the file's: change one in the file and the panel
    changes with it, and the number drawn is the file's own to the digit."""
    doc = make_doc(written)
    cell = doc["kinds"]["cpi"]["minute_level"]["horizons"]["30"]
    cell["premium"] = 4.4321
    put(tmp_path, doc)
    html = drawn(served(tmp_path), tmp_path)["html"]
    assert "4.43" in html
    cell["premium"] = 6.1234
    put(tmp_path, doc)
    html2 = drawn(served(tmp_path), tmp_path)["html"]
    assert "6.12" in html2 and "4.43" not in html2
    # The headline figures the page quotes about its own inputs are the file's.
    p = doc["parameters"]
    assert f"sample floor</td><td>{p['sample_floor']} (each half {p['half_floor']})" in html2
    tape = doc["tape"]
    assert f"{tape['first_date']} to {tape['last_date']}" in html2


def test_the_earnings_legs_and_the_day_level_were_left_off_the_panel(tmp_path, written):
    put(tmp_path, make_doc(written))
    body = served(tmp_path)
    html = drawn(body, tmp_path)["html"]
    legs = body["kinds"]["earnings"]["earnings_legs"]
    assert legs["after_hours_r5"]["label"] != "INSUFFICIENT"
    assert "After-close legs" in html and "after hours r5" in html
    assert "gap continues the after hours direction" in html
    assert "Day level" in html and "close to close bp" in html


def test_the_event_study_panel_is_in_the_learning_pane():
    html = INDEX.read_text(encoding="utf-8")
    learning = html[html.index('id="pane-learning"'):html.index('id="pane-system"')]
    for eid in ("evstudy-sec", "evstudy", "evstudy-asof", "evstudy-note", "t-evstudy"):
        assert f'id="{eid}"' in learning, f"#{eid} is not in the Learning tab"


# ------------------------------------------------------------------ readers and writers
KEY_PATTERN = r"(?:\??\.{k}\b|\[\s*[\"'`]{k}[\"'`]\s*\])"

#: Keys the study writes that the panel deliberately does not draw, each with the reason.
#: A key in neither this table nor the page's renderers fails the build, and so does an
#: entry here that the writer no longer writes (the table cannot rot).
NOT_DRAWN = {
    "schema": "checked by the reader (a file of another version is unreadable), not data",
    "study_code_sha256": "the writer's idempotence input; the page shows the input fingerprint",
    "dependencies_sha256": "the writer's idempotence input; the page shows the input fingerprint",
    "bot_windows_in_the_fingerprint": "drawn per kind as facing_existing_window.existing_window",
    "sample_floor_in_the_fingerprint": "the same number as parameters.sample_floor, which is drawn",
    "module": "the calendar module's name; the digest and row count identify it",
    "source_csv_sha256": "hashes of the research CSVs; the calendar digest identifies the rows",
    "kind": "a part of the pre-registered test's id (kind.P1), which is drawn",
    "test": "a part of the pre-registered test's id (kind.P1), which is drawn",
    "total_bp": "decay.excess repeats facing_existing_window.excess_total_bp, which is drawn",
    "total_interval90": "repeats facing_existing_window.excess_total_interval90, which is drawn",
    "share_inside_window": "repeats facing_existing_window.excess_share_inside_window",
    "share_interval90": "repeats facing_existing_window.excess_share_interval90",
}
#: Keys whose names are data, not fields: the children of these dicts are not field names.
DYNAMIC = {"earnings_legs", "horizons", "excluded", "excluded_by_year", "source_hosts_and_robots_verdicts",
           "source_csv_sha256", "bot_windows_in_the_fingerprint", "kinds", "cells",
           "day_level", "legs"}


def field_names(doc) -> set[str]:
    """Every field name the writer puts in the document (dynamic keys such as a horizon,
    a year, a host, a kind or a reason are data, so are not names)."""
    names: set[str] = set()

    def walk(node, under_dynamic=False):
        if isinstance(node, dict):
            for key, value in node.items():
                if not under_dynamic and not key.isdigit():
                    names.add(key)
                walk(value, key in DYNAMIC)
        elif isinstance(node, list):
            for item in node:
                walk(item, False)

    walk(doc)
    return names


def renderer_source() -> str:
    code = script_code()
    names = re.findall(r"(?m)^function\s+(es\w+|renderEventStudy)\(", code)
    assert "renderEventStudy" in names and len(names) >= 8, names
    return "\n".join(_renderer_source(code, n) for n in names)


def test_every_field_the_study_writes_has_a_reader(tmp_path, written):
    """The sibling of ``test_every_endpoint_the_api_serves_has_a_reader_in_the_page``. The
    study had a writer and no reader; the guard goes both ways: a field the writer adds and
    nobody draws fails the build, an endpoint that is served and never fetched fails it,
    and a field the endpoint serves that no renderer reads fails it."""
    # (1) the endpoint is fetched by the page, once, in the refresh.
    assert any(u.startswith("/api/event_study") for u in fetched_paths()), \
        "/api/event_study is served and the page never fetches it"
    assert any(getattr(r, "path", "") == "/api/event_study"
               for r in create_app(DashboardState()).routes)
    src = renderer_source()
    # (2) every field the writer puts in the file is read by a renderer, or is listed with
    # the reason it is not drawn.
    names = field_names(written)
    assert {"premium", "adjusted_p", "excess_share_inside_window", "steps",
            "median_abs_bp", "digest", "rows_read"} <= names, "the fixture lacks some fields"
    unread = sorted(k for k in names - set(NOT_DRAWN)
                    if not re.search(KEY_PATTERN.format(k=re.escape(k)), src))
    assert not unread, f"written by the study and drawn by nothing: {unread}"
    stale = sorted(k for k in NOT_DRAWN if k not in names)
    assert not stale, f"the table of fields not drawn lists fields the study no longer writes: {stale}"
    drawn_anyway = sorted(k for k in NOT_DRAWN
                          if re.search(KEY_PATTERN.format(k=re.escape(k)), src))
    assert not drawn_anyway, f"listed as not drawn, but a renderer reads them: {drawn_anyway}"
    # The duplicates the table relies on really are duplicates.
    for kind, block in written["kinds"].items():
        fw, ex = block["facing_existing_window"], block["minute_level"]["decay"].get("excess")
        if ex:
            assert (fw["excess_total_bp"], fw["excess_share_inside_window"]) \
                == (ex["total_bp"], ex["share_inside_window"]), kind
    # (3) every top-level and per-block field the endpoint serves is read by a renderer.
    put(tmp_path, make_doc(written))
    body = served(tmp_path)
    skipped = {"available", "status", "note", "path", "stale", "stale_reasons", "as_of",
               "as_of_age_s"}
    reads_in_page = renderer_source()
    unread = [k for k in body if k not in skipped
              and not re.search(rf"\bd\.{k}\b", reads_in_page)]
    assert not unread, f"served by /api/event_study and never read by the page: {unread}"
    for k in ("as_of", "as_of_age_s", "stale", "stale_reasons"):
        assert re.search(rf"\bd\.{k}\b", reads_in_page), f"the freshness field {k} is not read"
    # (4) a field the writer ADDS fails the test above: simulate one.
    grown = copy.deepcopy(written)
    grown["kinds"]["cpi"]["minute_level"]["a_field_nobody_reads"] = 1
    assert "a_field_nobody_reads" in field_names(grown) - set(NOT_DRAWN)
    assert not re.search(KEY_PATTERN.format(k="a_field_nobody_reads"), src)


def test_the_study_added_a_field_the_reader_did_not_serve(tmp_path, written):
    """The reader serves the document's own sections: anything the writer adds under a
    section it already serves reaches the page, and a new top-level section is named."""
    top = set(written)
    served_sections = {"parameters", "tape", "inputs", "reconciliation_with_1_october_study",
                       "preregistered", "kinds", "provenance", "not_a_recommendation", "as_of",
                       "schema"}
    assert top == served_sections, f"the study writes a section the reader does not know: {top - served_sections}"
    put(tmp_path, make_doc(written))
    body = served(tmp_path)
    assert set(body["kinds"]) == set(es.KINDS)
    for kind, block in written["kinds"].items():
        assert set(body["kinds"][kind]) == set(block), kind


def test_the_event_study_state_survived_a_restart_in_memory(tmp_path, written):
    """The file is the state: a fresh process reads the same answer, a rewritten file is
    read at once, and nothing is cached in a module."""
    put(tmp_path, make_doc(written))
    first = api_mod._event_study_payload(state_for(tmp_path), NOW)
    again = api_mod._event_study_payload(state_for(tmp_path), NOW)         # "a restart"
    assert first == again
    doc = make_doc(written)
    doc["kinds"]["cpi"]["minute_level"]["horizons"]["30"]["premium"] = 7.7777
    put(tmp_path, doc)
    changed = api_mod._event_study_payload(state_for(tmp_path), NOW)
    assert changed["kinds"]["cpi"]["minute_level"]["horizons"]["30"]["premium"] == 7.7777
    (tmp_path / "event_study.json").unlink()
    assert api_mod._event_study_payload(state_for(tmp_path), NOW)["status"] == "not_produced"


# ------------------------------------------------------------------ no recommendation, no control
BANNED = ("recommend", "should ", "you ought", "switch to", "better than", "worth buying",
          "prefer", "adopt", "we suggest", "go with", "widen", "narrow the", "shorten",
          "lengthen", "extend the window", "trade it", "buy ", "sell ")


def test_the_event_study_panel_offered_a_recommendation_or_a_control(tmp_path, written):
    put(tmp_path, make_doc(written))
    body = served(tmp_path)
    out = drawn(body, tmp_path)
    text = (out["html"] + " " + out["asof"] + " " + out["note"] + " " + out["tag"]).lower()
    # The study's own sentence is "measured; not a recommendation": that exact phrase is
    # the only place the word may appear.
    text = text.replace("not a recommendation", "")
    for word in BANNED:
        assert word not in text, f"the panel says {word!r}"
    assert es.NOT_A_RECOMMENDATION in out["html"]
    assert not [k for k in re.findall(r'"([a-z_0-9]+)":', json.dumps(body))
                if "recommend" in k and k != "not_a_recommendation"], "the payload carries advice"
    # No control: the page-wide lock holds, and sees a control placed in this section.
    html = INDEX.read_text(encoding="utf-8")
    assert violations(html) == []
    start = html.index('id="evstudy-sec"')
    for tag in ('<button type="button">use this window</button>', '<form action="/x"></form>',
                '<select><option>a</option></select>', '<input type="checkbox">',
                '<span onclick="x()">x</span>'):
        assert violations(html[:start] + tag + html[start:]), f"the lock did not see {tag!r}"
    # The panel's own markup and renderer contain none of them either.
    panel = html[start:html.index("</section>", start)]
    for tag in ("<button", "<form", "<input", "<select", "<textarea", "onclick", "href="):
        assert tag not in panel.lower() + renderer_source().lower(), tag


def test_the_event_study_endpoint_accepted_more_than_one_get(tmp_path, written):
    put(tmp_path, make_doc(written))
    client = TestClient(create_app(state_for(tmp_path)))
    assert client.get("/api/event_study").status_code == 200
    for verb in ("post", "put", "patch", "delete"):
        r = getattr(client, verb)("/api/event_study")
        assert r.status_code == 405, f"{verb.upper()} /api/event_study answered {r.status_code}"
    routes = [r for r in create_app(state_for(tmp_path)).routes
              if getattr(r, "path", "") == "/api/event_study"]
    assert len(routes) == 1 and routes[0].methods == {"GET"}


def test_the_event_study_reader_wrote_or_scheduled_something():
    """It reads one file. No write, no subprocess, no import of the writer script, no
    network, and no model."""
    tree = ast.parse(pathlib.Path(api_mod.__file__).read_text())
    ours = {"_es_path", "_es_unproduced", "_es_int", "_es_num", "_es_finite",
            "_es_shape_problem", "_es_demote", "_es_strip_if_insufficient", "_es_halves_agree",
            "_es_guard_labels", "_event_study_read", "_es_age_text", "_es_freshness",
            "_event_study_payload", "_event_study_feature_row"}
    used: set[str] = set()
    found = set()
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef) and fn.name in ours:
            found.add(fn.name)
            for n in ast.walk(fn):
                if isinstance(n, ast.Name):
                    used.add(n.id)
                elif isinstance(n, ast.Attribute):
                    used.add(n.attr)
                elif isinstance(n, ast.alias):
                    used.add(n.name)
    assert found == ours, f"the functions this checks have moved: {ours - found}"
    banned = {"write_text", "write_bytes", "open", "subprocess", "system", "Popen", "run",
              "execute", "historical_event_study", "unlink", "rename", "replace", "mkdir",
              "requests", "urlopen", "socket", "run_study", "load_tape", "write_text_atomically",
              "TradeClient", "webull"}
    assert not (used & banned), f"the event-study reader does more than read: {used & banned}"


# ------------------------------------------------------------------ the drive window
@pytest.mark.parametrize("absurd", [1e308, 1e18, 9e15, 1e12])
def test_an_absurd_drive_window_made_the_features_endpoint_answer_500(tmp_path, absurd):
    """``opening_drive_end_min`` is a ceiling key: a bad value is kept AS WRITTEN rather than
    replaced by a looser default (config.py ``_CEILINGS``), so the environment can really
    hand 1e308 to this page. ``timedelta`` overflowed and /api/features and
    /api/opening_drive answered 500 instead of "a window this page could not read"."""
    cfg = load_config({"TBOT_OPENING_DRIVE_END_MIN": repr(absurd)})
    assert cfg["opening_drive_end_min"] == absurd, "the configuration no longer keeps the value"
    cfg = {**cfg, "data_dir": str(tmp_path)}
    assert api_mod._drive_window(cfg) is None
    client = TestClient(create_app(DashboardState(config=cfg)), raise_server_exceptions=False)
    for path in ("/api/features", "/api/opening_drive"):
        r = client.get(path)
        assert r.status_code == 200, f"{path} answered {r.status_code} for {absurd}"
    row = next(x for x in client.get("/api/features").json()["features"]
               if x["name"] == "opening drive")
    assert "a window this page could not read" in row["evidence"]
    assert client.get("/api/opening_drive").json()["window"] is None
    # A real window still reads.
    good = api_mod._drive_window({**cfg, "opening_drive_end_min": 28.0,
                                  "opening_drive_first_entry_min": 1.0})
    assert good and good["label"].endswith("ET")


def test_both_ends_of_the_drive_window_were_absurd_together():
    assert api_mod._drive_window({"opening_drive_first_entry_min": 1e300,
                                  "opening_drive_end_min": 1e308}) is None


# ------------------------------------------------------------------ the browser check
def test_the_browser_check_does_not_look_for_the_event_study_panel():
    tree = ast.parse((ROOT / "scripts" / "verify_ui.py").read_text(encoding="utf-8"))
    ids = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in (
                "PANELS", "HOME_AND_GRAPHS"):
            ids |= {elt.elts[1].value for elt in node.value.elts}
    assert {"evstudy", "evstudy-asof"} <= ids
    html = INDEX.read_text(encoding="utf-8")
    for eid in ("evstudy", "evstudy-asof"):
        assert f'id="{eid}"' in html


def test_the_refresh_made_a_second_read_of_the_event_study(tmp_path):
    from tests.test_the_new_page_against_the_old_api import load_pre_ui7_fixture
    routes = {**load_pre_ui7_fixture(), "/api/shadow": {"available": True, "by_signal": []}}
    fetches = run_page(f"""
__responses={js(routes)};
const before=Object.assign({{}}, __fetches);
await refresh();
const made={{}};
for(const k of Object.keys(__fetches)) made[k]=__fetches[k]-(before[k]||0);
__out=made;""", tmp_path=tmp_path)
    assert fetches["/api/event_study"] == 1


def test_the_page_painted_the_event_study_from_a_tab_that_is_not_open(tmp_path):
    """The panel is drawn when the Learning tab is the one shown, from the refresh's own
    read, like its neighbours; the draw goes through ``dr("learning", ...)``."""
    code = script_code()
    assert re.search(r'dr\("learning","evstudy",\(\)=>renderEventStudy\(evs\)\)', code)
    assert "evs" in re.search(r"const D=\{[^}]*\}", code).group(0)
