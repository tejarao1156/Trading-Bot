"""The review script's block of the gap-max practice copy: ``_gap_max_report`` on a recorded session with the bar loaders pointed at the fixture (7 Dec 2026)."""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import types
from pathlib import Path

from tbot.market_calendar import session_for
from tests import _multi_tf_support as H
from tests._evening_arms_support import lot as arm_lot
from tests._gap_max_support import gm

ROOT = Path(__file__).resolve().parents[1]


def _script():
    spec = importlib.util.spec_from_file_location("daily_rule_review_gm", ROOT / "scripts" / "daily_rule_review.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _patched(monkeypatch):
    m = gm()
    day = H.days()[30]
    o, _c = H.fixture()[1][day]
    finals = tuple(m.FinalBar(b, f) for b, f in H.fixture()[0][day])
    monkeypatch.setattr(m, "load_finals", lambda data_dir, last_day, **kw: {day: finals})
    monkeypatch.setattr(m, "load_prior", lambda data_dir, d, open_: tuple(H.priors_at(day, o)))
    return day


def test_the_script_block_builds_section_5e_for_a_recorded_session(monkeypatch, tmp_path):
    day = _patched(monkeypatch)
    monkeypatch.setattr(gm(), "FIRST_COUNTED_DAY", day)         # fix round 1: lots before the first counted day are not read; the fixture session stands in for it
    x = arm_lot(day=day, opened="10:20", closed="15:41")
    arms = types.SimpleNamespace(arm_lots={day: ((x, "order-1"),)}, clean_days=frozenset({day}))
    report = _script()._gap_max_report(day, arms, {"rules": {}, "fills": {day: [{"side": "BUY", "price": 8.1, "qty": 1, "spread_at_fill": 0.2, "touch_price": 8.1, "touch_gap_s": 1.0, "limit_price": 8.15}]}},
                                       data_dir=tmp_path, out_dir=tmp_path)
    assert report.json["version"] == gm().gm_version()
    assert report.json["lots"][0]["judged"] is False                      # no record of the gate's readings on the order, and no held path
    assert report.json["fills"][0]["given_up_usd"] == 10.0
    assert "not judged" in "\n".join(report.lines)


def test_a_missing_arms_table_is_an_error_the_caller_notes(monkeypatch, tmp_path):
    day = _patched(monkeypatch)
    arms = types.SimpleNamespace(arm_lots=None, clean_days=frozenset())
    try:
        _script()._gap_max_report(day, arms, {"rules": {}, "fills": {}}, data_dir=tmp_path, out_dir=tmp_path)
    except RuntimeError as exc:
        assert "no lot" in str(exc)
        return
    raise AssertionError("an empty arms table must raise, never print an empty success")


def test_the_count_restarts_when_the_practice_version_changes(tmp_path):
    """The day files name their ``gap_max.version``: the count starts on the first day of the run of files that carry the CURRENT version; another version ends the run."""
    s = _script()
    cur = gm().gm_version()
    for d, v in ((dt.date(2026, 12, 7), "gmOLD"), (dt.date(2026, 12, 8), cur), (dt.date(2026, 12, 9), cur)):
        (tmp_path / f"{d.isoformat()}.json").write_text(json.dumps({"gap_max": {"version": v}}))
    versions = s._previous_gm_versions(tmp_path, dt.date(2026, 12, 10))
    assert versions[dt.date(2026, 12, 7)] == "gmOLD"
    _, start = s._arms_version_start(versions, cur, dt.date(2026, 12, 10))
    assert start == dt.date(2026, 12, 8)
    assert session_for(start) is not None
