"""CONSOLE-RELIABILITY (13 Nov 2026): ``configure_logging`` gains an optional
``log_path`` -- when given, a ``RotatingFileHandler`` is added ALONGSIDE the existing
console ``StreamHandler``, never in place of it (``tests/test_llm_gate_secrets.py``'s
own subprocess assertion depends on console output surviving this change). Bare calls
(``configure_logging()``, no ``log_path``) are byte-for-byte unaffected -- this is the
explicit, safe answer the two existing bare call sites (``test_can_still_trade.py``, the
subprocess in ``test_llm_gate_secrets.py``) needed before this landed.

This is the fix for ``logs/tbot.err.log`` -- "the only durable, append-only, multi-
outage liveness record this system has" (``app.py``'s own docstring) -- growing
unbounded (205MB and climbing, confirmed live on 13 Nov 2026). The file's own intent
survives: generous retention (100MB segments, 20 backups), not destroyed, just bounded.
"""
from __future__ import annotations

import logging
import logging.handlers

import tbot.app as app_mod
from tbot.app import build, configure_logging
from tbot.llm.shadow import configure_sidecar_logging

ROOT = logging.getLogger()


def _file_handlers():
    return [h for h in ROOT.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]


def test_configure_logging_with_no_path_adds_no_file_handler():
    configure_logging()
    assert _file_handlers() == []
    assert any(type(h) is logging.StreamHandler for h in ROOT.handlers)


def test_configure_logging_with_a_path_adds_a_rotating_handler_alongside_the_console_one(
        tmp_path):
    log_path = tmp_path / "tbot.err.log"
    configure_logging(log_path=log_path)
    handlers = _file_handlers()
    assert len(handlers) == 1
    assert handlers[0].baseFilename == str(log_path)
    # The console handler must still be there too -- added, never replaced.
    assert any(type(h) is logging.StreamHandler for h in ROOT.handlers)


def test_a_rotating_log_handler_actually_rotates_instead_of_growing_forever(tmp_path):
    """Named after the mistake the plan itself names: a handler that never rotates is
    the same unbounded-growth bug with extra steps."""
    log_path = tmp_path / "tbot.err.log"
    configure_logging(log_path=log_path, max_bytes=500, backup_count=2)
    log = logging.getLogger("tbot.test_log_rotation")
    for _ in range(200):
        log.warning("x" * 50)
    assert log_path.exists()
    assert log_path.stat().st_size <= 500 + 200, "the live file itself stayed bounded"
    assert (tmp_path / "tbot.err.log.1").exists(), "a rotated backup must have appeared"


def test_a_file_handler_does_not_remove_the_console_handler_on_a_later_call(tmp_path):
    """Regression-named after the real conflict found by verification:
    ``tests/test_llm_gate_secrets.py``'s own subprocess assertion depends on console
    output surviving ``configure_logging`` being called with a real log path."""
    configure_logging(log_path=tmp_path / "tbot.err.log")
    assert any(type(h) is logging.StreamHandler for h in ROOT.handlers)
    assert len(_file_handlers()) == 1


def test_build_with_no_rotation_dir_set_adds_no_file_handler(tmp_path, monkeypatch):
    """The safe default: every existing test and deployment that has never heard of
    ``TBOT_LOG_ROTATION_DIR`` keeps writing no file at all, exactly as before this
    feature existed."""
    captured = {}
    real = app_mod.configure_logging

    def capture(*args, **kwargs):
        captured.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(app_mod, "configure_logging", capture)
    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert captured.get("log_path") is None
    finally:
        a.close()


def test_build_with_a_rotation_dir_set_wires_the_real_path_through(tmp_path, monkeypatch):
    captured = {}
    real = app_mod.configure_logging

    def capture(*args, **kwargs):
        captured.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(app_mod, "configure_logging", capture)
    log_dir = tmp_path / "logs"
    a = build({"TBOT_DATA_DIR": str(tmp_path / "data"), "TBOT_DRY_RUN": "true",
              "TBOT_LOG_ROTATION_DIR": str(log_dir)})
    try:
        assert captured.get("log_path") == log_dir / "tbot.err.log"
    finally:
        a.close()


def test_sidecar_logging_with_no_path_adds_no_file_handler():
    """The sidecar's own equivalent -- deliberately NOT a cross-import of
    ``tbot.app.configure_logging``, matching this codebase's own established
    precedent of duplicating a little rather than coupling the LLM layer to the main
    app module (the sidecar is explicitly a separate process throughout this plan)."""
    configure_sidecar_logging()
    assert _file_handlers() == []
    assert any(type(h) is logging.StreamHandler for h in ROOT.handlers)


def test_sidecar_logging_with_a_path_adds_a_rotating_handler_too(tmp_path):
    log_path = tmp_path / "llm_sidecar.out.log"
    configure_sidecar_logging(log_path=log_path)
    handlers = _file_handlers()
    assert len(handlers) == 1
    assert handlers[0].baseFilename == str(log_path)
    assert any(type(h) is logging.StreamHandler for h in ROOT.handlers)
