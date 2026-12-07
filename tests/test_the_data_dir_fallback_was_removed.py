"""DATA-DIR (21 Nov 2026, join note N5 of W2-RECORDS): the four modules below no longer fall back to the live data folder.

NOT "no module": other places still name the folder as a default and are allow-listed with a reason in ``ALLOWED``
(``data/webull_chain.py``, ``data/sources.py``, ``research/opra_cache.py``, ``rules/store.default_rules_root`` and the
read-only panels of ``web/api.py``, ``web/macd_rsi_watch_view.py`` and ``web/rule_loop_view.py``), and ``scripts/`` is
not scanned (``scripts/historical_event_study.py`` writes ``~/.trading-bot/event_study.json`` by default).

The mistake. `config.get("data_dir") or str(Path.home() / ".trading-bot")` stood in four modules. A config with no
`data_dir` (a test, a probe) wrote the nightly marker into the LIVE `~/.trading-bot/`: on 21 Nov at 14:29 ET a file
`big_moves_nightly.json` appeared there from the PD-2 pass, which had the same line. W2-RECORDS removed that one. This
removes the other four: `parameter_tuner`, `shadow_auto_promotion` and `drive_earn_back` (they WRITE a once-a-day
marker) and `research_daily_report` (it READS the report). With no `data_dir` the three writers write nothing, return
`None` and log ONE error per process; the reader says "not produced".

Production changes nothing: `load_config` always sets `data_dir` (it derives `sqlite_path` from it).
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import pathlib
from pathlib import Path

import pytest

from tbot.learning import parameter_tuner as pt
from tbot.market_calendar import ET
from tbot.research import research_daily_report as rdr
from tbot.shadow_learning.learning import drive_earn_back as deb
from tbot.shadow_learning.learning import shadow_auto_promotion as sap
from tbot.storage.db import connect, migrate

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
AFTER_CLOSE = dt.datetime(2026, 11, 2, 16, 1, tzinfo=ET)          # a Monday, a trading day, after the 16:00 close
SUNDAY = dt.datetime(2026, 11, 1, 18, 0, tzinfo=ET)
NO_DATA_DIR = [{}, {"data_dir": ""}, {"data_dir": None}]


@pytest.fixture()
def ledger(tmp_path):
    (tmp_path / "ledger").mkdir()
    conn = connect(tmp_path / "ledger" / "tbot.sqlite3")
    migrate(conn)
    return conn


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A temporary HOME: a fallback to ``Path.home()/".trading-bot"`` lands here and is visible."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(folder))
    assert Path.home() == folder
    return folder


def _tuner(conn, cfg, now):
    return pt.maybe_run_nightly(conn, cfg, now=now)


def _sap(conn, cfg, now):
    return sap.maybe_run_nightly(conn, {"shadow_auto_promotion_enabled": True, **cfg}, now=now,
                                 apply_row=lambda *a, **k: pytest.fail("a settings write was attempted"))


def _drive(conn, cfg, now):
    return deb.maybe_run_nightly(conn, cfg, now=now)


WRITERS = [pytest.param(pt, _tuner, id="parameter_tuner"),
           pytest.param(sap, _sap, id="shadow_auto_promotion"),
           pytest.param(deb, _drive, id="drive_earn_back")]


def _said(module, monkeypatch):
    monkeypatch.setattr(module, "_NO_DATA_DIR_SAID", set())


@pytest.mark.parametrize("cfg", NO_DATA_DIR, ids=["absent", "empty", "none"])
@pytest.mark.parametrize("module,call", WRITERS)
def test_a_nightly_gate_fell_back_to_the_real_data_folder(module, call, cfg, ledger, home, caplog, monkeypatch):
    _said(module, monkeypatch)
    with caplog.at_level(logging.ERROR):
        assert call(ledger, cfg, AFTER_CLOSE) is None
        assert call(ledger, cfg, AFTER_CLOSE + dt.timedelta(minutes=5)) is None
    assert list(home.rglob("*")) == [], f"the gate wrote under HOME: {sorted(home.rglob('*'))}"
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert len(errors) == 1, f"expected ONE error for two calls, got {[r.getMessage() for r in errors]}"
    text = errors[0].getMessage()
    assert "data_dir" in text and module.__name__.rsplit(".", 1)[-1] in text, text


@pytest.mark.parametrize("module,call", WRITERS)
def test_a_nightly_gate_without_a_data_dir_wrote_a_marker_or_a_row(module, call, ledger, home, monkeypatch):
    _said(module, monkeypatch)
    call(ledger, {}, AFTER_CLOSE)
    assert not list(home.rglob("*_nightly.json"))
    assert ledger.execute("SELECT COUNT(*) FROM strategy_parameter_proposal").fetchone()[0] == 0
    assert ledger.execute("SELECT COUNT(*) FROM strategy_parameter_candidate").fetchone()[0] == 0


def test_the_drive_earn_back_read_the_ledger_with_no_data_dir(ledger, home, monkeypatch):
    _said(deb, monkeypatch)
    monkeypatch.setattr(deb, "compute_eligibility", lambda *a, **k: pytest.fail("eligibility was read"))
    assert deb.maybe_run_nightly(ledger, {}, now=AFTER_CLOSE) is None


@pytest.mark.parametrize("module,call", WRITERS)
def test_a_day_that_could_not_run_logged_a_data_dir_error(module, call, ledger, home, caplog, monkeypatch):
    """A Sunday is "not yet time", not a fault: no error before the gate would have run."""
    _said(module, monkeypatch)
    with caplog.at_level(logging.ERROR):
        assert call(ledger, {}, SUNDAY) is None
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


@pytest.mark.parametrize("module,call", WRITERS)
def test_a_configured_data_dir_still_runs(module, call, ledger, tmp_path, home, monkeypatch):
    """The fix removed a fallback, not the feature: a real `data_dir` (a str or a Path) writes its marker there."""
    _said(module, monkeypatch)
    for kind, folder in ((str, tmp_path / "data-a"), (Path, tmp_path / "data-b")):
        folder.mkdir()
        assert call(ledger, {"data_dir": kind(folder)}, AFTER_CLOSE) is not None, kind
        assert list(folder.glob("*_nightly.json")), f"no marker was written in {folder}"
        assert list(home.rglob("*")) == []


def test_the_report_reader_read_the_real_folder_with_no_data_dir(home):
    for data_dir in (None, ""):
        out = rdr.served_view(data_dir, AFTER_CLOSE)
        assert out["available"] is False and out["status"] == "not_produced", out
        assert "data_dir" in out["why"], out
    assert list(home.rglob("*")) == []


def test_the_report_reader_still_reads_a_configured_folder(tmp_path):
    out = rdr.served_view(tmp_path, AFTER_CLOSE)
    assert out["status"] == "not_produced" and "data_dir" not in out["why"], out


# ------------------------------------------------------------------ the text guard
ALLOWED = {
    # file (relative to src/tbot): (how many `.trading-bot` constants, why it stays)
    "config.py": (1, "DEFAULTS['data_dir']: the one legitimate default; load_config always sets data_dir"),
    "data/sources.py": (1, "the news slot state; tests/conftest.py sets _SLOT_STATE_PATH to None per test"),
    "data/webull_chain.py": (1, "the shared request window; tests/conftest.py sets TBOT_CHAIN_RATE_DIR per test"),
    "research/opra_cache.py": (1, "a read-only research cache default"),
    # Review note 7 (22 Nov 2026): the first reason said "every function takes the root" and that nothing outside the module
    # calls it. `scripts/rule_loop.py:124` uses it as the default of `--rules-root`, and the nightly loop runs on that
    # default, so removing it would change what the loop reads. Kept on purpose, and named by its caller.
    "shadow_learning/rules/store.py": (1, "default_rules_root(): the default of `--rules-root` in scripts/rule_loop.py, "
                                          "which the nightly loop runs on"),
    # D12 (25 Nov 2026, fix round): six became three. The three that went were the model layer's own routes (the
    # council, the daily review and the console history), deleted with that layer. The three that stay are read-only
    # panels: `_bars_payload`, `_cost_alternatives_payload` and `_es_path`. G1 of the removal of 5 Dec 2026: three became two
    # (`_cost_alternatives_payload` went with its route), and the two read-only views `web/macd_rsi_watch_view.py` and
    # `web/rule_loop_view.py` went with their routes.
    "web/api.py": (2, "read-only dashboard panels (`_bars_payload`, `_es_path`): a "
                      "follow-up row (F-DATADIR-READERS), not a writer"),
}
FIXED = ("learning/parameter_tuner.py", "shadow_learning/learning/shadow_auto_promotion.py",
         "shadow_learning/learning/drive_earn_back.py", "research/research_daily_report.py")


def _live_folder_constants() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in sorted(SRC.rglob("*.py")):
        count = sum(1 for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                    if isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and (node.value.startswith("~/.trading-bot") or node.value == ".trading-bot"))
        if count:
            found[str(path.relative_to(SRC))] = count
    return found


def test_a_module_in_src_names_the_live_data_folder_as_a_fallback():
    found = _live_folder_constants()
    unexpected = {f: n for f, n in found.items() if f not in ALLOWED}
    assert not unexpected, (
        f"a module names the live data folder: {unexpected}. A state or report file is written only under the "
        f"configured data_dir; add it to ALLOWED only with a reason a reviewer accepts")
    for fixed in FIXED:
        assert fixed not in found, f"{fixed} falls back to the live data folder again"
    for name, (count, _why) in ALLOWED.items():
        assert found.get(name) == count, (
            f"{name} no longer has {count} live-folder constant(s) ({found.get(name)}): remove or update its "
            f"ALLOWED entry so the list stays honest")


def test_the_four_modules_say_no_fallback_in_their_own_words():
    for relative in FIXED[:3]:
        text = (SRC / relative).read_text(encoding="utf-8")
        assert "_NO_DATA_DIR_SAID" in text, relative
        assert "no fallback" in text.lower(), relative
