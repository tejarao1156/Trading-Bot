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


RECON_ROW = {"date": "2025-10-02", "close_to_close_pct": -5.1146,
             "published_reference_pct": -5.11, "difference_bp": -0.46}
"""A reconciliation row as the writer makes it on the real tape (the synthetic tape has
none, so a test of that section adds one)."""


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


def test_an_event_study_larger_than_any_the_writer_makes_was_read_whole(tmp_path, written, monkeypatch):
    """The size ceiling is a branch of its own: a file over it is unreadable and is not
    parsed (a runaway file must not be loaded into the dashboard's memory)."""
    put(tmp_path, make_doc(written))
    size = (tmp_path / "event_study.json").stat().st_size
    assert served(tmp_path)["status"] == "ok"                   # under the real ceiling
    monkeypatch.setattr(api_mod, "_ES_MAX_BYTES", size - 1)
    parsed = []
    real_loads = json.loads
    monkeypatch.setattr(json, "loads", lambda *a, **k: parsed.append(1) or real_loads(*a, **k))
    body = served(tmp_path)
    assert body["available"] is False and body["status"] == "unreadable"
    assert "larger than any study" in body["note"]
    assert not parsed, "the oversized file was parsed before it was refused"
    assert feature_row(tmp_path)["state"] == "DOWN"
    monkeypatch.setattr(api_mod, "_ES_MAX_BYTES", size)         # exactly at the ceiling is fine
    assert served(tmp_path)["status"] == "ok"


@pytest.mark.parametrize("error", [RuntimeError("boom"), TypeError("bad"), ValueError("v"),
                                   AttributeError("a"), ZeroDivisionError("z")])
def test_the_features_row_for_the_event_study_raised(tmp_path, written, monkeypatch, error):
    """A registry row never raises, whatever the file or the freshness check does: it is
    DOWN and says what failed. (The row's own net is the one under test, so it is called
    directly: the endpoint above it has a net of its own that would hide a missing one.)"""
    put(tmp_path, make_doc(written))

    def boom(*args, **kwargs):
        raise error

    monkeypatch.setattr(api_mod, "_es_freshness", boom)
    state, since, why = api_mod._event_study_feature_row(state_for(tmp_path), "2026-10-03")
    assert state == api_mod.DOWN and since == "2026-10-03"
    assert type(error).__name__ in why and "could not be read" in why
    # The reader itself failing, rather than the freshness check, is caught the same way.
    monkeypatch.undo()
    monkeypatch.setattr(api_mod, "_event_study_read", boom)
    state, _since, why = api_mod._event_study_feature_row(state_for(tmp_path), "2026-10-03")
    assert state == api_mod.DOWN and type(error).__name__ in why


def test_an_unreadable_event_study_raised_when_the_path_was_a_directory(tmp_path):
    (tmp_path / "event_study.json").mkdir()
    # The reader itself must answer 'unreadable' and never raise: the endpoint has an outer net that
    # would answer 'unreadable' anyway, so a test through the endpoint alone passed with the inner
    # OSError handling removed (the EV-2 verifier's one decorative test). Call the inner reader.
    status, doc, note, _path = api_mod._event_study_read(state_for(tmp_path))
    assert status == "unreadable" and doc is None
    assert "IsADirectoryError" in note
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
    # The floor named is the one the cell or the file holds, not a typed 30.
    other = {k: v for k, v in cell.items() if k != "floor"}
    row = run_page(f"__out=esCellRow('|r(15)|',{js(other)},41,true);", tmp_path=tmp_path)
    assert "n 7 is below the floor of 41" in " ".join(str(c) for c in row)
    row = run_page(f"__out=esCellRow('|r(15)|',{js({**cell, 'floor': 52})},41,true);",
                   tmp_path=tmp_path)
    assert "n 7 is below the floor of 52" in " ".join(str(c) for c in row)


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
    # An unknown label on a measured cell (not on a test) is called UNLABELLED, never
    # passed on as it was written; and the page draws that word, not the invented one.
    odd = copy.deepcopy(doc)
    odd["kinds"]["cpi"]["minute_level"]["horizons"]["30"]["label"] = "A GREAT FIND"
    odd["kinds"]["cpi"]["minute_level"]["horizons"]["10"]["label"] = None
    put(tmp_path, odd)
    cpi_h = served(tmp_path)["kinds"]["cpi"]["minute_level"]["horizons"]
    assert cpi_h["30"]["label"] == "UNLABELLED" and cpi_h["10"]["label"] == "UNLABELLED"
    shown = drawn(served(tmp_path), tmp_path)["html"]
    assert "UNLABELLED" in shown and "A GREAT FIND" not in shown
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
    # The headline figures the page quotes about its own inputs are the file's. They are
    # set to values no fixture and no default holds, so a floor typed into the page (30, and
    # 15 for a half) cannot pass by being equal to the file's.
    p = doc["parameters"]
    p.update(sample_floor=41, half_floor=19, control_lookback_sessions=53, control_min=23,
             bootstrap_resamples=1777, bootstrap_seed=424242, carry_limit=0.13,
             decay_step=7, decay_max=133, settled_premium=1.37, alpha=0.03)
    doc["tape"].update(first_date="2017-03-05", last_date="2027-02-06", bars=1234567)
    put(tmp_path, doc)
    html3 = drawn(served(tmp_path), tmp_path)["html"]
    assert "sample floor</td><td>41 (each half 19)" in html3
    assert "previous 53 clean sessions, at least 23" in html3
    assert "1777 bootstrap resamples of events, seed 424242; alpha 0.03" in html3
    assert "at most 0.13 of its minutes carried" in html3
    assert "every 7 minutes to +133; settled at a premium of 1.37 or less" in html3
    assert "2017-03-05 to 2027-02-06, 1234567 one-minute bars" in html3
    assert "30 (each half 15)" not in html3


def test_the_earnings_legs_and_the_day_level_were_left_off_the_panel(tmp_path, written):
    put(tmp_path, make_doc(written))
    body = served(tmp_path)
    html = drawn(body, tmp_path)["html"]
    legs = body["kinds"]["earnings"]["earnings_legs"]
    assert legs["after_hours_r5"]["label"] != "INSUFFICIENT"
    assert "After-close legs" in html and "after hours r5" in html
    assert "gap continues the after hours direction" in html
    assert "Day level" in html and "close to close bp" in html


def test_the_event_study_panel_is_cut_from_shadow_learning():
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) named this panel
    explicitly, among four, as research scaffolding to cut from the new Shadow/Learning tab
    (plan section 5: "precedent, cost alternatives, event study, research run"). `renderEventStudy`
    is left defined (this file's own fixture-driven tests exercise it directly), but it is no
    longer called from `refresh()`/`paint()` and its markup is gone."""
    html = INDEX.read_text(encoding="utf-8")
    for eid in ("evstudy-sec", "evstudy", "evstudy-asof", "evstudy-note", "t-evstudy"):
        assert f'id="{eid}"' not in html, f"#{eid} should be gone"
    code = script_code()
    assert 'dr("learning","evstudy",()=>renderEventStudy(evs))' not in code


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


#: Top-level fields of the file that the endpoint deliberately does not pass on, each with
#: the reason. ``as_of`` is served (re-expressed in Eastern, beside its age), so it is not
#: here. An entry that is not in the file, or that the endpoint serves anyway, fails the
#: build, so the table cannot rot.
NOT_SERVED = {
    "schema": "checked by the reader (a file of another version is unreadable), not data",
}


def unserved(doc, body, path=()) -> list[str]:
    """Every key path the file holds that the served body does not (the writer-to-endpoint
    hop). Walks the two in step, lists by index. A cell the reader holds INSUFFICIENT is
    served without its result numbers, by design, so those keys are not owed."""
    missing: list[str] = []
    if isinstance(doc, dict):
        if not isinstance(body, dict):
            return [".".join(map(str, path)) or "<root>"]
        owed_none = doc.get("label") == "INSUFFICIENT" and "n" in doc
        for key, value in doc.items():
            where = (*path, key)
            if path == () and key in NOT_SERVED:
                continue
            if owed_none and key in api_mod._ES_RESULT_KEYS:
                continue
            if key not in body:
                missing.append(".".join(map(str, where)))
            else:
                missing += unserved(value, body[key], where)
    elif isinstance(doc, list):
        if not isinstance(body, list) or len(body) < len(doc):
            return [".".join(map(str, path))]
        for i, value in enumerate(doc):
            missing += unserved(value, body[i], (*path, i))
    return missing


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
    # (1) LAYOUT C, group 1, step 8 (26 Nov 2026, his answer 9: "Stop the 8 unused data reads: yes"): the page no longer fetches this
    # endpoint, because no panel draws it (the panel was cut on 5 Nov 2026 and the read stayed). It stays SERVED, for its own API tests
    # and for the feature-status row; tests/test_the_page_stopped_reading_what_nothing_draws.py holds that the page does not read it.
    assert not any(u.startswith("/api/data/event_study") for u in fetched_paths()), \
        "the page reads /api/event_study again: nothing draws it"
    assert any(getattr(r, "path", "") == "/api/event_study"
               for r in create_app(DashboardState()).routes), "/api/event_study is not served any more"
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
    # (3b) the hop from the file to the endpoint: every key path the file holds, down to
    # inputs.calendar.* and the reconciliation rows, is in the body. Reading a name in the
    # page proves nothing if the endpoint never copies the field.
    doc_served = make_doc(written)
    doc_served["reconciliation_with_1_october_study"] = [dict(RECON_ROW)]
    put(tmp_path, doc_served)
    body = served(tmp_path)
    assert not [k for k in NOT_SERVED if k not in doc_served], "NOT_SERVED lists a field the study lacks"
    assert not [k for k in NOT_SERVED if k in body], "NOT_SERVED lists a field the endpoint serves"
    gone = unserved(doc_served, body)
    assert not gone, f"written by the study and never served by /api/event_study: {gone}"
    # ... and the check itself sees each way the hop breaks.
    for victim in (("reconciliation_with_1_october_study",), ("inputs", "calendar", "rows"),
                   ("inputs", "calendar", "q3_2026_earnings_date_verified_at_source"),
                   ("inputs", "tape_rows"), ("reconciliation_with_1_october_study", 0, "difference_bp"),
                   ("parameters", "sample_floor"),
                   ("tape", "first_date"), ("preregistered", "tests", 0, "adjusted_p"),
                   ("kinds", "cpi", "minute_level", "decay")):
        broken = copy.deepcopy(body)
        holder = broken
        for step in victim[:-1]:
            holder = holder[step]
        del holder[victim[-1]]
        assert unserved(doc_served, broken), f"the hop check did not see {victim} dropped"
    # (4) a field the writer ADDS fails the test above: simulate one.
    grown = copy.deepcopy(written)
    grown["kinds"]["cpi"]["minute_level"]["a_field_nobody_reads"] = 1
    assert "a_field_nobody_reads" in field_names(grown) - set(NOT_DRAWN)
    assert not re.search(KEY_PATTERN.format(k="a_field_nobody_reads"), src)


def test_the_study_added_a_field_the_reader_did_not_serve(tmp_path, written):
    """The endpoint serves the document's own sections: a field the writer adds under any
    section it already serves reaches the page, and a new top-level section is named by the
    diff of the served body against the file (not against a hand-typed list)."""
    doc = make_doc(written)
    doc["reconciliation_with_1_october_study"] = [dict(RECON_ROW)]
    put(tmp_path, doc)
    body = served(tmp_path)
    # Every key path in the file is in the body, and the sections that are plain data are
    # the file's own, to the value.
    assert unserved(doc, body) == []
    for section in ("parameters", "tape", "inputs", "reconciliation_with_1_october_study",
                    "provenance", "not_a_recommendation"):
        assert body[section] == doc[section], f"{section} is not what the study wrote"
    assert set(body["kinds"]) == set(es.KINDS)
    for kind, block in doc["kinds"].items():
        assert set(body["kinds"][kind]) == set(block), kind
    # A field the writer adds, at every depth the endpoint hands on, reaches the body.
    grown = copy.deepcopy(doc)
    grown["inputs"]["a_new_input"] = {"x": 1}
    grown["inputs"]["calendar"]["a_new_calendar_fact"] = "yes"
    grown["parameters"]["a_new_parameter"] = 7
    grown["tape"]["a_new_tape_fact"] = "t"
    grown["reconciliation_with_1_october_study"][0]["a_new_column"] = 1
    grown["kinds"]["cpi"]["a_new_block"] = {"n": 1, "label": "DESCRIPTION", "z": 2}
    put(tmp_path, grown)
    grown_body = served(tmp_path)
    assert unserved(grown, grown_body) == []
    assert grown_body["inputs"]["calendar"]["a_new_calendar_fact"] == "yes"
    assert grown_body["inputs"]["a_new_input"] == {"x": 1}
    assert grown_body["parameters"]["a_new_parameter"] == 7
    assert grown_body["reconciliation_with_1_october_study"][0]["a_new_column"] == 1
    # A whole new top-level section is the one thing the endpoint copies by name: the diff
    # must name it, so the build fails until someone serves it.
    new_section = copy.deepcopy(doc)
    new_section["a_new_section"] = {"x": 1}
    assert unserved(new_section, body) == ["a_new_section"]


def test_a_calendar_check_the_study_recorded_as_no_was_drawn_as_unknown(tmp_path, written):
    """The study records ``q3_2026_earnings_date_verified_at_source = false``. The endpoint
    rebuilt the calendar block without that key, so the page said "unknown": a softer
    answer than the file gave (and unknown is not a recorded no). The page now says no."""
    key = "q3_2026_earnings_date_verified_at_source"
    assert written["inputs"]["calendar"][key] is False, "the writer no longer records the check"
    for recorded, word in ((False, "no"), (True, "yes")):
        doc = make_doc(written)
        doc["inputs"]["calendar"][key] = recorded
        put(tmp_path, doc)
        body = served(tmp_path)
        assert body["inputs"]["calendar"][key] is recorded
        html = drawn(body, tmp_path)["html"]
        assert f"verified at its source: {word}" in html, (recorded, "the verdict was softened")
        assert "verified at its source: unknown" not in html
    # A file that does not hold the verdict at all is the one case that is "unknown".
    doc = make_doc(written)
    del doc["inputs"]["calendar"][key]
    put(tmp_path, doc)
    assert "verified at its source: unknown" in drawn(served(tmp_path), tmp_path)["html"]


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
    # No control: the page-wide lock still holds on the page as a whole. UI-8 step 1
    # (2026-11-05) cut this panel's own markup (id="evstudy-sec" is gone, see
    # test_the_event_study_panel_is_cut_from_shadow_learning above), so the section-local mutation
    # check that used to insert a control right before it no longer has an anchor; the renderer
    # itself -- still defined, still exercised directly above -- is checked instead.
    html = INDEX.read_text(encoding="utf-8")
    assert violations(html) == []
    assert 'id="evstudy-sec"' not in html
    for tag in ("<button", "<form", "<input", "<select", "<textarea", "onclick", "href="):
        assert tag not in renderer_source().lower(), tag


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
def test_the_browser_check_no_longer_lists_the_cut_event_study_panel():
    """This test used to guard against the panel silently falling out of the browser check
    while still shipping on the page. UI-8 step 1 (2026-11-05) removed the panel itself on
    purpose (see test_the_event_study_panel_is_cut_from_shadow_learning above), so the correct
    state now is that NEITHER scripts/verify_ui.py nor index.html mentions it."""
    tree = ast.parse((ROOT / "scripts" / "verify_ui.py").read_text(encoding="utf-8"))
    ids = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in (
                "PANELS", "HOME_AND_GRAPHS"):
            ids |= {elt.elts[1].value for elt in node.value.elts}
    assert not ({"evstudy", "evstudy-asof"} & ids)
    html = INDEX.read_text(encoding="utf-8")
    for eid in ("evstudy", "evstudy-asof"):
        assert f'id="{eid}"' not in html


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
    # Layout C, step 8 (26 Nov 2026): the refresh made ONE read of it (the old assertion); it makes none, because nothing draws it.
    assert not fetches.get("/api/event_study") and not fetches.get("/api/data/event_study"), fetches


def test_the_page_painted_the_event_study_from_a_tab_that_is_not_open(tmp_path):
    """UI-8 step 1 (2026-11-05) cut this panel from the page (see
    test_the_event_study_panel_is_cut_from_shadow_learning); it is no longer drawn through
    ``dr(...)`` from anywhere, though ``evs`` is still read into ``D`` (the fetch is
    unconditional, proved above) in case a future panel wants it."""
    code = script_code()
    assert 'dr("learning","evstudy",()=>renderEventStudy(evs))' not in code
    # Layout C, step 8 (26 Nov 2026): `evs` is no longer read into `D` either: the read went with the draw it never had.
    assert not re.search(r"\bevs\b", re.search(r"const D=\{[^}]*\}", code).group(0))
