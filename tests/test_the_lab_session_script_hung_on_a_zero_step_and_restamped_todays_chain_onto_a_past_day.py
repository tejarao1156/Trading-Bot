"""scripts/measure_lab_session.py: two ways its "measurement" was not one.

**A zero step never ended.** ``--step`` was an unbounded int and the replay loop
is ``while at < session.close: ... at += step``. ``--step 0`` (or a negative
step) never advances, so the script ran ``lab.run_cycle`` forever and printed
nothing. It is now refused at argument parsing, before any fetch.

**Today's chain was replayed onto a past session.** Without ``--chain`` the
script fetches the *current* Cboe payload, and ``_restamp`` rewrites only
``snapshot_ts``/``ingest_ts``. So ``--day 2026-09-14`` run on 2026-09-23 carried
the 23rd's spot and the 23rd's expiries into the 14th and called the entry and
exit counts a measurement -- and the docstring's own example was exactly that
invocation. A live fetch may now only be replayed onto the session it belongs
to: the most recent one at or before today, Eastern. A past session needs the
payload saved that day, passed with ``--chain``.

Since the Webull-only sweep (WO-B) there is no live fetch at all: ``--chain`` is
required, and every argument set with one must still reach the read. Each is
asserted to get there, with ``_fetch`` replaced so no lab session is run.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "measure_lab_session.py"


class _ReachedFetch(Exception):
    """Raised by the stand-in ``_fetch``: the arguments were accepted."""


def _load(monkeypatch, today: dt.date):
    spec = importlib.util.spec_from_file_location("measure_lab_session", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    seen: list[Path | None] = []

    def fetch(path):
        seen.append(path)
        raise _ReachedFetch(path)

    monkeypatch.setattr(mod, "_fetch", fetch)
    monkeypatch.setattr(mod, "_today_eastern", lambda: today)
    return mod, seen


WED = dt.date(2026, 9, 23)
SAT = dt.date(2026, 9, 19)


# --- the zero step ---------------------------------------------------------

@pytest.mark.parametrize("step", ["0", "-1", "-15"])
def test_a_zero_or_negative_step_is_refused_before_it_can_loop_forever(
        monkeypatch, tmp_path, capsys, step):
    mod, seen = _load(monkeypatch, WED)
    saved = tmp_path / "chain.json"
    saved.write_bytes(b"{}")
    with pytest.raises(SystemExit) as exc:
        mod.main(["--step", step, "--chain", str(saved), "--day", "2026-09-14"])
    assert exc.value.code == 2
    assert seen == [], "the step must be refused before any chain is read"
    assert "--step" in capsys.readouterr().err


@pytest.mark.parametrize("step", ["1", "5", "400"])
def test_a_positive_step_is_still_accepted(monkeypatch, tmp_path, step):
    mod, seen = _load(monkeypatch, WED)
    saved = tmp_path / "chain.json"
    saved.write_bytes(b"{}")
    with pytest.raises(_ReachedFetch):
        mod.main(["--step", step, "--chain", str(saved)])
    assert seen == [saved]


# --- today's chain onto a past session ------------------------------------

def test_a_live_chain_is_not_restamped_onto_a_past_session(monkeypatch, capsys):
    mod, seen = _load(monkeypatch, WED)
    with pytest.raises(SystemExit) as exc:
        mod.main(["--day", "2026-09-14"])
    assert exc.value.code == 2
    assert seen == [], "nothing may be fetched for a replay that is refused"
    assert "--chain" in capsys.readouterr().err


def test_a_live_chain_is_not_restamped_onto_a_future_session(monkeypatch):
    mod, seen = _load(monkeypatch, SAT)
    with pytest.raises(SystemExit) as exc:
        mod.main(["--day", "2026-09-21"])
    assert exc.value.code == 2
    assert seen == []


def test_the_docstring_example_no_longer_replays_a_live_chain_onto_a_past_day():
    doc = SCRIPT.read_text()
    for line in doc.splitlines():
        if "measure_lab_session.py --day" in line:
            assert "--chain" in line, line


@pytest.mark.parametrize("today, argv", [
    (WED, []),                               # the default: today's session
    (WED, ["--day", "2026-09-23"]),          # naming today explicitly
    (SAT, []),                               # weekend: Friday's session
    (SAT, ["--day", "2026-09-19"]),          # a Saturday that resolves to Friday
    (SAT, ["--day", "2026-09-18"]),          # Friday named on the weekend
])
def test_the_lab_session_script_fetched_live_cboe_when_given_no_chain(
        monkeypatch, capsys, today, argv):
    """The script used to fetch ``cdn.cboe.com`` live when ``--chain`` was
    omitted. Cboe is no longer a source this project calls (Webull-only sweep,
    WO-B), so no argument set without ``--chain`` may reach a fetch at all.

    Mutation: reinstate the URL and make ``--chain`` optional again -- the
    default run reaches ``_fetch(None)`` instead of exiting 2."""
    mod, seen = _load(monkeypatch, today)
    with pytest.raises(SystemExit) as exc:
        mod.main(argv)
    assert exc.value.code == 2
    assert seen == [], "a live fetch must not be reachable"
    assert "--chain" in capsys.readouterr().err
    assert "cdn.cboe.com" not in SCRIPT.read_text(), (
        "the script still names the live Cboe endpoint")


@pytest.mark.parametrize("today, argv", [
    (WED, []),
    (WED, ["--day", "2026-09-23"]),
    (SAT, []),
    (SAT, ["--day", "2026-09-19"]),
    (SAT, ["--day", "2026-09-18"]),
])
def test_a_saved_chain_still_replays_on_every_session_the_live_path_did(
        monkeypatch, tmp_path, today, argv):
    mod, seen = _load(monkeypatch, today)
    saved = tmp_path / "chain.json"
    saved.write_bytes(b"{}")
    with pytest.raises(_ReachedFetch):
        mod.main([*argv, "--chain", str(saved)])
    assert seen == [saved]


def test_a_saved_chain_may_still_be_replayed_onto_any_past_session(
        monkeypatch, tmp_path):
    mod, seen = _load(monkeypatch, WED)
    saved = tmp_path / "chain-2026-09-14.json"
    saved.write_bytes(b"{}")
    with pytest.raises(_ReachedFetch):
        mod.main(["--day", "2026-09-14", "--chain", str(saved)])
    assert seen == [saved]
